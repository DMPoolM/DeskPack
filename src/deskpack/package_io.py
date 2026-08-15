from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import stat
import tempfile
import zipfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Dict, Iterable, List, Optional, Set, Tuple

from pydantic import ValidationError

from .constants import (
    HIGH_RISK_EXECUTABLES,
    MAX_REVISIONS,
    SCHEMA_VERSION,
    SUPPORTED_SCHEMA_VERSIONS,
    WORK_DIR,
)
from .models import (
    FileReference,
    ResourceKind,
    WorkspaceManifest,
    WorkspaceRevision,
    WorkspaceStatus,
    resource_file_path,
    utc_now,
)

MAX_ENTRY_SIZE = 2 * 1024 * 1024 * 1024
MAX_ARCHIVE_SIZE = 8 * 1024 * 1024 * 1024
# DeskPack 只生成 UUID 格式的工作包标识;附件释放目录名必须满足该白名单,
# 防止外部包的 package_id 通过绝对路径或 .. 把文件释放到任意位置。
PACKAGE_ID_PATTERN = re.compile(
    r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$"
)


class PackageError(RuntimeError):
    pass


class UnsafePackageError(PackageError):
    pass


@dataclass
class PackageContents:
    path: Path
    manifest: WorkspaceManifest
    revision: WorkspaceRevision
    context: str
    source_schema_version: int = SCHEMA_VERSION


def _json_bytes(model: object) -> bytes:
    payload = model.model_dump(mode="json")  # type: ignore[attr-defined]
    return json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8")


def _safe_member(name: str) -> PurePosixPath:
    normalized = name.replace("\\", "/")
    path = PurePosixPath(normalized)
    if (
        not normalized
        or normalized.startswith("/")
        or path.is_absolute()
        or ".." in path.parts
        or any(":" in part for part in path.parts)
    ):
        raise UnsafePackageError(f"不安全的压缩包路径: {name}")
    return path


def validate_archive(path: Path) -> None:
    try:
        with zipfile.ZipFile(path, "r") as archive:
            seen: Set[str] = set()
            total = 0
            for info in archive.infolist():
                member = _safe_member(info.filename)
                canonical = member.as_posix()
                if canonical in seen:
                    raise UnsafePackageError(f"重复的压缩包条目: {canonical}")
                seen.add(canonical)
                mode = info.external_attr >> 16
                if stat.S_ISLNK(mode):
                    raise UnsafePackageError(f"压缩包不能包含符号链接: {canonical}")
                if info.file_size > MAX_ENTRY_SIZE:
                    raise UnsafePackageError(f"压缩包条目过大: {canonical}")
                total += info.file_size
                if total > MAX_ARCHIVE_SIZE:
                    raise UnsafePackageError("压缩包解压后过大")
                if info.compress_size and info.file_size / info.compress_size > 10000:
                    raise UnsafePackageError(f"压缩比异常: {canonical}")
            if "manifest.json" not in seen:
                raise PackageError("工作包缺少 manifest.json")
    except zipfile.BadZipFile as exc:
        raise PackageError("工作包不是有效的 ZIP 文件") from exc


def _validate_launcher(revision: WorkspaceRevision, trusted: bool) -> None:
    if trusted:
        return
    for window in revision.windows:
        if window.kind == ResourceKind.TERMINAL:
            continue
        executable = Path(window.executable)
        if not executable.is_absolute():
            raise UnsafePackageError(f"外部工作包含相对启动路径: {window.executable}")
        if executable.name.lower() in HIGH_RISK_EXECUTABLES:
            raise UnsafePackageError(f"外部工作包含高风险启动器: {executable.name}")


def _normalized_model(data: bytes, model_type):
    try:
        payload = json.loads(data)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise PackageError("工作包元数据无效") from exc
    source_version = int(payload.get("schema_version", 1))
    if source_version not in SUPPORTED_SCHEMA_VERSIONS:
        raise PackageError(f"不支持的工作包版本: {source_version}")
    payload["schema_version"] = SCHEMA_VERSION
    try:
        return model_type.model_validate(payload), source_version
    except ValidationError as exc:
        raise PackageError("工作包元数据无效") from exc


def load_package(path: Path, revision_id: Optional[str] = None, trusted: bool = True) -> PackageContents:
    path = Path(path)
    validate_archive(path)
    try:
        with zipfile.ZipFile(path, "r") as archive:
            manifest, source_schema_version = _normalized_model(
                archive.read("manifest.json"), WorkspaceManifest
            )
            selected = revision_id or manifest.current_revision
            if selected not in manifest.revision_ids:
                raise PackageError(f"修订不存在: {selected}")
            revision, _ = _normalized_model(
                archive.read(f"revisions/{selected}.json"), WorkspaceRevision
            )
            context = archive.read("context.md").decode("utf-8") if "context.md" in archive.namelist() else ""
    except KeyError as exc:
        raise PackageError(f"工作包缺少文件: {exc}") from exc
    except (ValidationError, UnicodeDecodeError) as exc:
        raise PackageError("工作包元数据无效") from exc
    _validate_launcher(revision, trusted)
    return PackageContents(path, manifest, revision, context, source_schema_version)


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def package_digest(path: Path) -> str:
    return _sha256(Path(path))


def _attach_files(revision: WorkspaceRevision) -> Dict[str, Path]:
    assets: Dict[str, Path] = {}
    for resource in revision.windows:
        source = resource_file_path(resource)
        if not resource.copy_into_package or source is None or not source.is_file():
            continue
        digest = _sha256(source)
        asset_path = f"assets/{digest}/{source.name}"
        resource.file = resource.file or FileReference(original_path=str(source))
        resource.file.sha256 = digest
        resource.file.size = source.stat().st_size
        resource.file.asset_path = asset_path
        assets.setdefault(asset_path, source)
    return assets


def _referenced_assets(revisions: Iterable[WorkspaceRevision]) -> Set[str]:
    return {
        window.file.asset_path
        for revision in revisions
        for window in revision.windows
        if window.file and window.file.asset_path
    }


def save_revision(
    path: Path,
    name: str,
    revision: WorkspaceRevision,
    context: str = "",
    status: WorkspaceStatus = WorkspaceStatus.PAUSED,
) -> WorkspaceManifest:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    old_manifest: Optional[WorkspaceManifest] = None
    old_revisions: List[WorkspaceRevision] = []
    old_assets: Dict[str, bytes] = {}
    if path.exists():
        loaded = load_package(path, trusted=True)
        old_manifest = loaded.manifest
        with zipfile.ZipFile(path, "r") as archive:
            for revision_id in old_manifest.revision_ids:
                old_revision, _ = _normalized_model(
                    archive.read(f"revisions/{revision_id}.json"), WorkspaceRevision
                )
                old_revisions.append(old_revision)
            for item in archive.infolist():
                if item.filename.startswith("assets/"):
                    old_assets[item.filename] = archive.read(item.filename)

    revisions_by_id = {item.revision_id: item for item in old_revisions}
    revisions_by_id[revision.revision_id] = revision
    ordered_ids = [rid for rid in (old_manifest.revision_ids if old_manifest else []) if rid != revision.revision_id]
    ordered_ids.append(revision.revision_id)
    ordered_ids = ordered_ids[-MAX_REVISIONS:]
    kept = [revisions_by_id[rid] for rid in ordered_ids]
    new_assets = _attach_files(revision)
    referenced = _referenced_assets(kept)

    manifest = WorkspaceManifest(
        package_id=old_manifest.package_id if old_manifest else None,
        name=name,
        status=status,
        created_at=old_manifest.created_at if old_manifest else utc_now(),
        updated_at=utc_now(),
        current_revision=revision.revision_id,
        revision_ids=ordered_ids,
        source_machine=os.environ.get("COMPUTERNAME", ""),
    ) if old_manifest else WorkspaceManifest(
        name=name,
        status=status,
        current_revision=revision.revision_id,
        revision_ids=ordered_ids,
        source_machine=os.environ.get("COMPUTERNAME", ""),
    )

    handle, temporary_name = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=path.parent)
    os.close(handle)
    temporary = Path(temporary_name)
    try:
        with zipfile.ZipFile(temporary, "w", zipfile.ZIP_DEFLATED, allowZip64=True) as archive:
            archive.writestr("manifest.json", _json_bytes(manifest))
            archive.writestr("context.md", context.encode("utf-8"))
            for item in kept:
                archive.writestr(f"revisions/{item.revision_id}.json", _json_bytes(item))
            for asset_path in sorted(referenced):
                if asset_path in new_assets:
                    archive.write(new_assets[asset_path], asset_path)
                elif asset_path in old_assets:
                    archive.writestr(asset_path, old_assets[asset_path])
        load_package(temporary, trusted=True)
        backup = path.with_suffix(path.suffix + ".bak")
        if path.exists():
            shutil.copy2(path, backup)
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)
    return manifest


def _validated_work_root(package_id: str) -> Path:
    if not PACKAGE_ID_PATTERN.fullmatch(package_id):
        raise UnsafePackageError("工作包标识无效，拒绝释放附件")
    work_root = WORK_DIR.resolve()
    destination_root = (work_root / package_id).resolve()
    if destination_root.parent != work_root:
        raise UnsafePackageError("附件释放目录越界")
    return destination_root


def materialize_file(package: PackageContents, reference: FileReference) -> Optional[Path]:
    original = Path(reference.original_path)
    if original.exists():
        return original
    if not reference.asset_path:
        return None
    member = _safe_member(reference.asset_path).as_posix()
    destination_root = _validated_work_root(package.manifest.package_id)
    destination = (destination_root / Path(*PurePosixPath(member).parts[1:])).resolve()
    if destination_root not in destination.parents:
        raise UnsafePackageError("附件提取路径越界")
    destination.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(package.path, "r") as archive:
        data = archive.read(member)
    if reference.sha256 and hashlib.sha256(data).hexdigest() != reference.sha256:
        raise PackageError("附件校验失败")
    destination.write_bytes(data)
    return destination


def list_packages(directory: Path) -> List[PackageContents]:
    packages: List[PackageContents] = []
    for path in sorted(Path(directory).glob("*.wspack"), key=lambda p: p.stat().st_mtime, reverse=True):
        try:
            packages.append(load_package(path, trusted=True))
        except PackageError:
            continue
    return packages
