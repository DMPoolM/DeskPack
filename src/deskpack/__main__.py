from __future__ import annotations

import sys

from .native_messaging import invoked_by_browser, run_native_host


def main() -> int:
    if "--self-test" in sys.argv:
        return _self_test()
    if "--native-host" in sys.argv or invoked_by_browser():
        return run_native_host()
    from .app import run_app
    return run_app()


def _self_test() -> int:
    import tempfile
    from pathlib import Path

    from .models import CaptureScope, WorkspaceRevision
    from .package_io import load_package, save_revision
    from .platform_win import enumerate_monitors
    from .virtual_desktops import VirtualDesktopService

    with tempfile.TemporaryDirectory(prefix="DeskPack-selftest-") as directory:
        path = Path(directory) / "test.wspack"
        revision = WorkspaceRevision(
            revision_id="self-test", scope=CaptureScope.CURRENT_DESKTOP,
            desktops=VirtualDesktopService().desktops(), monitors=enumerate_monitors(),
        )
        save_revision(path, "self-test", revision)
        loaded = load_package(path)
        return 0 if loaded.revision.revision_id == "self-test" else 1


if __name__ == "__main__":
    raise SystemExit(main())
