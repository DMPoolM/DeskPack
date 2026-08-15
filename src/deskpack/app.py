from __future__ import annotations

import sys
from pathlib import Path

from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication

from .browser_bridge import BrowserBridge
from .config import load_config, save_config
from .platform_win import enable_dpi_awareness
from .ui import MainWindow


def _load_app_icon() -> QIcon:
    candidates = []
    if getattr(sys, "frozen", False):
        base = Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
        candidates.append(base / "assets" / "deskpack.ico")
    candidates.append(Path(__file__).resolve().parents[2] / "assets" / "deskpack.ico")
    for candidate in candidates:
        if candidate.is_file():
            return QIcon(str(candidate))
    return QIcon()


def run_app() -> int:
    enable_dpi_awareness()
    application = QApplication(sys.argv)
    application.setApplicationName("DeskPack")
    application.setOrganizationName("DeskPack")
    icon = _load_app_icon()
    if not icon.isNull():
        application.setWindowIcon(icon)
    application.setStyle("Fusion")
    application.setStyleSheet("""
        QWidget { color: #202426; }
        QMainWindow, QDialog { background: #f5f6f7; }
        QToolBar { background: #ffffff; border: 0; border-bottom: 1px solid #d7dadd; spacing: 4px; padding: 6px; }
        QToolButton { padding: 6px 8px; }
        QListWidget, QLineEdit, QPlainTextEdit, QComboBox, QTableWidget { background: #ffffff; border: 1px solid #c9cdd1; }
        QListWidget::item { padding: 10px 8px; border-bottom: 1px solid #e5e7e9; }
        QListWidget::item:selected { background: #dfeee7; color: #183a2b; }
        QPushButton { min-height: 30px; padding: 0 14px; border: 1px solid #aeb4b8; background: #ffffff; }
        QPushButton:hover { background: #eef1f2; }
        QPushButton:default { background: #1f6b4f; color: #ffffff; border-color: #1f6b4f; }
        QStatusBar { background: #ffffff; color: #3e4549; }
        QToolTip { background: #202426; color: #ffffff; border: 1px solid #202426; }
        QHeaderView::section { background: #eceff0; border: 0; border-right: 1px solid #d6d9db; padding: 6px; }
    """)
    config = load_config()
    save_config(config)
    bridge = BrowserBridge()
    bridge.start()
    window = MainWindow(config, bridge)
    window.show()
    application.aboutToQuit.connect(bridge.stop)
    return application.exec()
