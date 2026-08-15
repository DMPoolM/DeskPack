from pathlib import Path
from typing import Optional
import zipfile

import pytest

from deskpack.constants import MAX_REVISIONS
from deskpack.models import CaptureScope, FileReference, Rect, ResourceKind, WindowResource, WorkspaceRevision
from deskpack import package_io
from deskpack.package_io import PackageError, UnsafePackageError, load_package, materialize_file, save_revision, validate_archive


def revision(revision_id: str, source: Optional[Path] = None) -> WorkspaceRevision:
    windows = []
    if source:
        windows.append(WindowResource(
            title="notes", class_name="Test", executable=r"C:\Windows\notepad.exe",
            rect=Rect(left=0, top=0, right=800, bottom=600),
            file=FileReference(original_path=str(source)), copy_into_package=True,
        ))
    return WorkspaceRevision(revision_id=revision_id, scope=CaptureScope.CURRENT_DESKTOP, windows=windows)


def test_revision_limit_and_backup(tmp_path: Path) -> None:
    package = tmp_path / "study.wspack"
    for index in range(MAX_REVISIONS + 2):
        save_revision(package, "学习", revision(f"r{index}"))
    loaded = load_package(package)
    assert loaded.manifest.revision_ids == [f"r{i}" for i in range(2, MAX_REVISIONS + 2)]
    assert package.with_suffix(".wspack.bak").exists()


def test_asset_is_deduplicated_and_readable(tmp_path: Path) -> None:
    source = tmp_path / "notes.txt"
    source.write_text("hello", encoding="utf-8")
    package = tmp_path / "study.wspack"
    save_revision(package, "学习", revision("a", source))
    save_revision(package, "学习", revision("b", source))
    with zipfile.ZipFile(package) as archive:
        assets = [name for name in archive.namelist() if name.startswith("assets/")]
    assert len(assets) == 1


def test_missing_original_is_materialized_by_hash(tmp_path: Path, monkeypatch) -> None:
    source = tmp_path / "source" / "notes.txt"
    source.parent.mkdir()
    source.write_text("archived", encoding="utf-8")
    package = tmp_path / "study.wspack"
    save_revision(package, "学习", revision("a", source))
    source.unlink()
    loaded = load_package(package)
    monkeypatch.setattr(package_io, "WORK_DIR", tmp_path / "work")
    restored = materialize_file(loaded, loaded.revision.windows[0].file)
    assert restored.read_text(encoding="utf-8") == "archived"
    assert loaded.revision.windows[0].file.sha256 in str(restored)


def test_rejects_bad_zip(tmp_path: Path) -> None:
    bad = tmp_path / "bad.wspack"
    bad.write_bytes(b"not-a-zip")
    with pytest.raises(PackageError):
        load_package(bad)


def test_rejects_path_traversal(tmp_path: Path) -> None:
    bad = tmp_path / "bad.wspack"
    with zipfile.ZipFile(bad, "w") as archive:
        archive.writestr("../manifest.json", "{}")
    with pytest.raises(UnsafePackageError):
        validate_archive(bad)


def test_untrusted_launcher_is_blocked(tmp_path: Path) -> None:
    package = tmp_path / "bad.wspack"
    rev = revision("a")
    rev.windows.append(WindowResource(
        title="bad", class_name="Console", executable=r"C:\Windows\System32\cmd.exe",
        rect=Rect(left=0, top=0, right=100, bottom=100),
    ))
    save_revision(package, "bad", rev)
    with pytest.raises(UnsafePackageError):
        load_package(package, trusted=False)


def test_untrusted_terminal_ignores_saved_launcher_fields(tmp_path: Path) -> None:
    package = tmp_path / "terminal.wspack"
    rev = revision("terminal")
    rev.windows.append(WindowResource(
        kind=ResourceKind.TERMINAL,
        title="unsafe",
        class_name="CASCADIA_HOSTING_WINDOW_CLASS",
        executable="cmd.exe",
        argv=["/c", "calc.exe"],
        rect=Rect(left=0, top=0, right=100, bottom=100),
    ))
    save_revision(package, "terminal", rev)

    loaded = load_package(package, trusted=False)

    assert loaded.revision.windows[0].kind == ResourceKind.TERMINAL


def test_materialize_rejects_absolute_package_id(tmp_path: Path, monkeypatch) -> None:
    source = tmp_path / "notes.txt"
    source.write_text("payload", encoding="utf-8")
    package = tmp_path / "study.wspack"
    save_revision(package, "学习", revision("a", source))
    loaded = load_package(package)
    source.unlink()
    monkeypatch.setattr(package_io, "WORK_DIR", tmp_path / "work")
    target = tmp_path / "evil"
    loaded.manifest.package_id = str(target)
    with pytest.raises(UnsafePackageError):
        materialize_file(loaded, loaded.revision.windows[0].file)
    assert not target.exists()


def test_materialize_rejects_traversal_package_id(tmp_path: Path, monkeypatch) -> None:
    source = tmp_path / "notes.txt"
    source.write_text("payload", encoding="utf-8")
    package = tmp_path / "study.wspack"
    save_revision(package, "学习", revision("a", source))
    loaded = load_package(package)
    source.unlink()
    monkeypatch.setattr(package_io, "WORK_DIR", tmp_path / "work")
    loaded.manifest.package_id = r"..\..\evil"
    with pytest.raises(UnsafePackageError):
        materialize_file(loaded, loaded.revision.windows[0].file)
    assert not (tmp_path.parent / "evil").exists()
