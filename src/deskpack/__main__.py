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
    import os
    import tempfile
    from pathlib import Path

    from .models import CaptureScope, WorkspaceRevision
    from .package_io import load_package, save_revision
    from .platform_win import enumerate_monitors
    from .virtual_desktops import VirtualDesktopService

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    with tempfile.TemporaryDirectory(prefix="DeskPack-selftest-") as directory:
        path = Path(directory) / "test.wspack"
        revision = WorkspaceRevision(
            revision_id="self-test", scope=CaptureScope.CURRENT_DESKTOP,
            desktops=VirtualDesktopService().desktops(), monitors=enumerate_monitors(),
        )
        save_revision(path, "self-test", revision)
        loaded = load_package(path)
        if loaded.revision.revision_id != "self-test":
            return 1
        return _ui_smoke(directory)


def _ui_smoke(library_dir: str) -> int:
    """离屏构造主窗口并触发库刷新,验证 UI/后台任务链路在冻结环境中可用。"""
    from PySide6.QtCore import QThreadPool
    from PySide6.QtWidgets import QApplication

    from .browser_bridge import BrowserBridge
    from .config import AppConfig
    from .ui import MainWindow

    application = QApplication.instance() or QApplication(sys.argv[:1])
    window = MainWindow(
        AppConfig(library_dir=library_dir, minimize_to_tray=False),
        BrowserBridge(),
    )
    window.refresh_library()
    QThreadPool.globalInstance().waitForDone(5000)
    application.processEvents()
    window.close()
    window.deleteLater()
    application.processEvents()
    QThreadPool.globalInstance().waitForDone(5000)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
