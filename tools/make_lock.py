"""Regenerate requirements-lock.txt with the full transitive dependency closure.

Pins every transitive dependency of the runtime/build/test requirements to the
exact version installed in the current environment. Requirements that only
apply to package extras are skipped, and environment markers are evaluated
against the running interpreter. Run with the project interpreter from the
repository root:

    python tools/make_lock.py
"""
from __future__ import annotations

import re
import sys
from importlib import metadata as importlib_metadata
from pathlib import Path

from packaging.requirements import Requirement

SECTIONS = (
    ("运行时依赖", ("PySide6", "psutil", "pydantic", "pyvda", "pywin32")),
    ("构建依赖", ("PyInstaller",)),
    ("测试依赖", ("pytest", "pytest-cov")),
)
SKIP = {"deskpack"}
_CANONICAL = re.compile(r"[-_.]+")


def canonical(name: str) -> str:
    return _CANONICAL.sub("-", name).lower()


def required_names(dist_name: str):
    """Yield non-extra, environment-applicable requirement names of a distribution."""
    try:
        entries = importlib_metadata.requires(dist_name) or []
    except importlib_metadata.PackageNotFoundError:
        return
    for entry in entries:
        try:
            requirement = Requirement(entry)
        except Exception:
            continue
        if requirement.marker is not None and "extra" in str(requirement.marker):
            continue
        if requirement.marker is not None:
            try:
                if not requirement.marker.evaluate():
                    continue
            except Exception:
                continue
        yield requirement.name


def closure(roots) -> dict:
    pinned = {}
    seen = set()
    queue = list(roots)
    while queue:
        name = queue.pop(0)
        key = canonical(name)
        if key in seen or key in SKIP:
            continue
        seen.add(key)
        try:
            version = importlib_metadata.version(name)
        except importlib_metadata.PackageNotFoundError:
            continue
        pinned[key] = (name, version)
        for dependency in required_names(name):
            if canonical(dependency) not in seen:
                queue.append(dependency)
    return pinned


def main() -> int:
    output = Path(__file__).resolve().parents[1] / "requirements-lock.txt"
    lines = [
        "# DeskPack 完整依赖锁(含传递依赖,版本取自当前环境,已排除 extras)。",
        "# 重新生成：python tools/make_lock.py",
        "",
    ]
    for title, roots in SECTIONS:
        pinned = closure(roots)
        lines.append(f"# {title}")
        for key in sorted(pinned):
            name, version = pinned[key]
            lines.append(f"{name}=={version}")
        lines.append("")
    output.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")
    print(f"wrote {output}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
