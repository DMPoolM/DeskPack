"""最小 UI 冒烟测试:离屏构造主窗口并退出,防止槽/线程改造引入运行时崩溃。"""
import os
import shutil
import tempfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QThreadPool
from PySide6.QtWidgets import QApplication, QLabel

from deskpack.browser_bridge import BrowserBridge
from deskpack.config import AppConfig
from deskpack.models import CaptureScope, CapturedWorkspace
from deskpack.ui import CaptureDialog, MainWindow


@pytest.fixture(scope="module")
def application():
    app = QApplication.instance() or QApplication([])
    yield app
    QThreadPool.globalInstance().waitForDone(5000)


def test_main_window_constructs_and_refreshes_library(application) -> None:
    library = tempfile.mkdtemp(prefix="deskpack-ui-")
    try:
        config = AppConfig(library_dir=library, minimize_to_tray=False)
        bridge = BrowserBridge()
        window = MainWindow(config, bridge)
        try:
            application.processEvents()
            window.refresh_library()
            QThreadPool.globalInstance().waitForDone(5000)
            application.processEvents()
            assert window.packages == []
            assert window.library.count() == 0
        finally:
            window.close()
            window.deleteLater()
            application.processEvents()
    finally:
        shutil.rmtree(library, ignore_errors=True)


def test_capture_dialog_shows_capture_warnings(application) -> None:
    warning_text = "浏览器未连接或未响应，检测到的浏览器窗口和标签页未保存"
    captured = CapturedWorkspace(
        scope=CaptureScope.CURRENT_DESKTOP,
        desktops=[], monitors=[], windows=[], browser_windows=[],
        capture_warnings=[warning_text],
    )
    dialog = CaptureDialog(captured)
    try:
        labels = [label.text() for label in dialog.findChildren(QLabel)]
        assert any(warning_text in text for text in labels)
    finally:
        dialog.close()
        dialog.deleteLater()
        application.processEvents()
