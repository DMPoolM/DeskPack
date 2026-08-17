from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path
from typing import List, Optional

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QAction, QCloseEvent, QDesktopServices, QIcon
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QCheckBox, QComboBox, QDialog, QFileDialog,
    QFormLayout, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QListWidget,
    QMainWindow, QMessageBox, QPlainTextEdit, QPushButton, QSplitter, QStyle,
    QSystemTrayIcon, QTableWidget, QTableWidgetItem, QToolBar, QVBoxLayout, QWidget, QMenu,
)

from .browser_bridge import BrowserBridge
from .capture import capture_workspace
from .config import AppConfig, save_config
from .models import CaptureScope, ResourceKind, WorkspaceRevision, WorkspaceStatus
from .native_messaging import register_native_host
from .package_io import PackageContents, list_packages, load_package, package_digest, save_revision
from .restore import close_captured_resources, preflight_missing_desktops, restore_workspace
from .resource_display import resource_display_text, resource_type_label
from .tasks import Task, keep_alive, run_task
from .terminal_adapter import (
    POWERSHELL_MARKER_BEGIN,
    TerminalIntegrationError,
    enable_terminal_persistence,
    inspect_terminal_environment,
    install_powershell_integration,
    preflight_terminal_resources,
    query_powershell_profiles,
    remove_powershell_integration,
    restore_terminal_persistence,
    terminal_settings_path,
)


class CaptureDialog(QDialog):
    def __init__(self, captured, parent=None) -> None:
        super().__init__(parent)
        self.captured = captured
        self.setWindowTitle("确认保存内容")
        self.resize(900, 540)
        layout = QVBoxLayout(self)
        label = QLabel(f"发现 {len(captured.windows)} 个应用窗口和 {len(captured.browser_windows)} 个浏览器窗口")
        layout.addWidget(label)
        for warning in getattr(captured, "capture_warnings", []) or []:
            warning_label = QLabel(f"警告：{warning}")
            warning_label.setWordWrap(True)
            warning_label.setStyleSheet("color: #8a3b2e; font-weight: bold;")
            layout.addWidget(warning_label)
        self.table = QTableWidget(len(captured.windows) + len(captured.browser_windows), 5)
        self.table.setHorizontalHeaderLabels(["保存", "类型", "窗口或资源", "桌面", "文件入包"])
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.Stretch)
        row = 0
        for resource in captured.windows:
            include = QCheckBox()
            include.setChecked(True)
            self.table.setCellWidget(row, 0, include)
            self.table.setItem(row, 1, QTableWidgetItem(resource_type_label(resource)))
            self.table.setItem(row, 2, QTableWidgetItem(resource_display_text(resource)))
            self.table.setItem(row, 3, QTableWidgetItem(resource.desktop_name or f"桌面 {resource.desktop_ordinal}"))
            copy = QCheckBox()
            copy.setEnabled(resource.file is not None)
            self.table.setCellWidget(row, 4, copy)
            row += 1
        for resource in captured.browser_windows:
            include = QCheckBox()
            include.setChecked(True)
            self.table.setCellWidget(row, 0, include)
            self.table.setItem(row, 1, QTableWidgetItem(resource.browser))
            self.table.setItem(row, 2, QTableWidgetItem(f"{resource.title} ({len(resource.tabs)} 个标签页)"))
            self.table.setItem(row, 3, QTableWidgetItem(resource.desktop_name or f"桌面 {resource.desktop_ordinal}"))
            self.table.setItem(row, 4, QTableWidgetItem("-"))
            row += 1
        layout.addWidget(self.table)
        buttons = QHBoxLayout()
        buttons.addStretch()
        cancel = QPushButton("取消")
        cancel.clicked.connect(self.reject)
        confirm = QPushButton("保存所选内容")
        confirm.setDefault(True)
        confirm.clicked.connect(self._accept)
        buttons.addWidget(cancel)
        buttons.addWidget(confirm)
        layout.addLayout(buttons)

    def _accept(self) -> None:
        row = 0
        for resource in self.captured.windows:
            resource.enabled = self.table.cellWidget(row, 0).isChecked()
            copy = self.table.cellWidget(row, 4)
            resource.copy_into_package = bool(copy and copy.isChecked())
            row += 1
        for resource in self.captured.browser_windows:
            resource.enabled = self.table.cellWidget(row, 0).isChecked()
            row += 1
        self.accept()


class SupportStatusDialog(QDialog):
    def __init__(self, config: AppConfig, parent=None) -> None:
        super().__init__(parent)
        self.config = config
        self._tasks: List[Task] = []
        self.setWindowTitle("应用支持状态")
        self.resize(650, 360)
        layout = QVBoxLayout(self)
        self.office_status = QLabel()
        self.terminal_status = QLabel()
        self.powershell_status = QLabel()
        for widget in (self.office_status, self.terminal_status, self.powershell_status):
            widget.setWordWrap(True)
            layout.addWidget(widget)
        actions = QHBoxLayout()
        enable_terminal = QPushButton("启用 Terminal 布局保存")
        enable_terminal.clicked.connect(self._enable_terminal)
        enable_powershell = QPushButton("启用 PowerShell 目录上报")
        enable_powershell.clicked.connect(self._enable_powershell)
        actions.addWidget(enable_terminal)
        actions.addWidget(enable_powershell)
        layout.addLayout(actions)
        secondary = QHBoxLayout()
        open_settings = QPushButton("打开 Terminal 设置目录")
        open_settings.clicked.connect(
            lambda: QDesktopServices.openUrl(terminal_settings_path().parent.as_uri())
        )
        undo = QPushButton("撤销 DeskPack 集成")
        undo.clicked.connect(self._undo)
        refresh = QPushButton("重新检测")
        refresh.clicked.connect(self.refresh_status)
        secondary.addWidget(open_settings)
        secondary.addStretch()
        secondary.addWidget(undo)
        secondary.addWidget(refresh)
        layout.addLayout(secondary)
        close = QPushButton("关闭")
        close.clicked.connect(self.accept)
        layout.addWidget(close, alignment=Qt.AlignRight)
        self.refresh_status()

    def refresh_status(self) -> None:
        environment = inspect_terminal_environment()
        self.office_status.setText(
            "Microsoft Office：Word、Excel、PowerPoint COM 适配器已启用（打开文档时检测）。"
        )
        if environment.settings_error:
            terminal_text = environment.settings_error + "；需要人工设置 firstWindowPreference。"
        elif not environment.launcher:
            terminal_text = "Windows Terminal：未找到 wt.exe。"
        else:
            persistence = "已启用" if environment.persistence_enabled else "未启用"
            terminal_text = (
                f"Windows Terminal：已找到；布局持久化{persistence}；"
                f"检测到 {len(environment.profiles)} 个 Profile。"
            )
        self.terminal_status.setText(terminal_text)
        self.powershell_status.setText("正在检测 PowerShell…")
        keep_alive(
            run_task(
                query_powershell_profiles,
                on_done=self._profiles_ready,
                on_error=self._profiles_error,
            ),
            self._tasks,
        )

    def _profiles_ready(self, profiles) -> None:
        integrated = []
        for label, path in profiles.items():
            try:
                text = path.read_text(encoding="utf-8")
            except OSError:
                text = ""
            if POWERSHELL_MARKER_BEGIN in text:
                integrated.append(label)
        names = "、".join(integrated) if integrated else "无"
        self.powershell_status.setText(
            f"PowerShell 工作目录上报：{names}（仅 PowerShell 系列承诺准确目录）。"
        )

    def _profiles_error(self, error: str) -> None:
        self.powershell_status.setText(f"PowerShell 工作目录上报：检测失败（{error}）。")

    def _enable_terminal(self) -> None:
        path = terminal_settings_path()
        try:
            payload = json.loads(path.read_text(encoding="utf-8-sig"))
            original = payload.get("firstWindowPreference") if isinstance(payload, dict) else None
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            QMessageBox.warning(
                self,
                "需要人工设置",
                "settings.json 含注释或格式无法严格解析。请在 Terminal 设置中将 "
                "firstWindowPreference 设为 persistedWindowLayout。",
            )
            return
        if QMessageBox.question(
            self,
            "修改 Terminal 设置",
            "DeskPack 将备份 settings.json，并启用持久化窗口布局。是否继续？",
            QMessageBox.Yes | QMessageBox.Cancel,
            QMessageBox.Cancel,
        ) != QMessageBox.Yes:
            return
        try:
            backup = enable_terminal_persistence(path)
        except TerminalIntegrationError as exc:
            QMessageBox.warning(self, "无法自动修改", str(exc))
            return
        self.config.terminal_original_first_window_preference = original
        self.config.terminal_settings_backup_path = str(backup)
        self.config.terminal_integration_enabled = True
        save_config(self.config)
        self.refresh_status()

    def _enable_powershell(self) -> None:
        profiles = query_powershell_profiles()
        if not profiles:
            QMessageBox.warning(self, "未找到 PowerShell", "未能查询 PowerShell profile 路径。")
            return
        if QMessageBox.question(
            self,
            "修改 PowerShell profile",
            "DeskPack 将备份并用标记块包装 prompt，以向 Terminal 上报当前目录。是否继续？",
            QMessageBox.Yes | QMessageBox.Cancel,
            QMessageBox.Cancel,
        ) != QMessageBox.Yes:
            return
        for path in profiles.values():
            backup = install_powershell_integration(path)
            self.config.powershell_profile_backups[str(path)] = str(backup)
        self.config.terminal_integration_enabled = True
        save_config(self.config)
        self.refresh_status()

    def _undo(self) -> None:
        if QMessageBox.question(
            self,
            "撤销集成",
            "只恢复 Terminal 的原设置并删除 DeskPack PowerShell 标记块。是否继续？",
            QMessageBox.Yes | QMessageBox.Cancel,
            QMessageBox.Cancel,
        ) != QMessageBox.Yes:
            return
        try:
            if self.config.terminal_settings_backup_path:
                restore_terminal_persistence(
                    terminal_settings_path(),
                    self.config.terminal_original_first_window_preference,
                )
            for profile in list(self.config.powershell_profile_backups):
                remove_powershell_integration(Path(profile))
        except TerminalIntegrationError as exc:
            QMessageBox.warning(self, "撤销失败", str(exc))
            return
        self.config.terminal_integration_enabled = False
        self.config.terminal_settings_backup_path = ""
        self.config.powershell_profile_backups.clear()
        save_config(self.config)
        self.refresh_status()


class MainWindow(QMainWindow):
    def __init__(self, config: AppConfig, bridge: BrowserBridge) -> None:
        super().__init__()
        self.config = config
        self.bridge = bridge
        self.packages = []
        self._tasks: List[Task] = []
        self._saving = False
        self._restoring = False
        self.setWindowTitle("桌面工作包")
        self.resize(1080, 680)
        self.setMinimumSize(820, 520)
        self._build_ui()
        self._build_tray()
        self.refresh_library()
        self.browser_timer = QTimer(self)
        self.browser_timer.timeout.connect(self._update_browser_status)
        self.browser_timer.start(2000)

    def _icon(self, standard) -> QIcon:
        return self.style().standardIcon(standard)

    def _build_ui(self) -> None:
        toolbar = QToolBar("主操作")
        toolbar.setMovable(False)
        self.addToolBar(toolbar)
        self.restore_action = QAction(self._icon(QStyle.SP_BrowserReload), "恢复", self)
        self.restore_action.triggered.connect(self.restore_selected)
        import_action = QAction(self._icon(QStyle.SP_DialogOpenButton), "导入工作包", self)
        import_action.triggered.connect(self.import_package)
        register_action = QAction(self._icon(QStyle.SP_ComputerIcon), "注册浏览器连接", self)
        register_action.triggered.connect(self.register_browser)
        extension_action = QAction(self._icon(QStyle.SP_DirOpenIcon), "打开扩展目录", self)
        extension_action.triggered.connect(self.open_extension_directory)
        support_action = QAction(self._icon(QStyle.SP_DialogHelpButton), "应用支持状态", self)
        support_action.triggered.connect(self.show_support_status)
        folder_action = QAction(self._icon(QStyle.SP_DirIcon), "打开工作包目录", self)
        folder_action.triggered.connect(lambda: QDesktopServices.openUrl(self.config.library_path.as_uri()))
        delete_action = QAction(self._icon(QStyle.SP_TrashIcon), "删除", self)
        delete_action.triggered.connect(self.delete_selected)
        toolbar.addActions([self.restore_action, import_action])
        toolbar.addSeparator()
        toolbar.addActions([folder_action, delete_action])
        toolbar.addSeparator()
        toolbar.addActions([register_action, extension_action, support_action])

        splitter = QSplitter()
        library_panel = QWidget()
        library_layout = QVBoxLayout(library_panel)
        library_layout.setContentsMargins(12, 12, 8, 12)
        library_layout.addWidget(QLabel("工作包库"))
        self.library = QListWidget()
        self.library.currentRowChanged.connect(self._show_package)
        library_layout.addWidget(self.library)
        refresh = QPushButton("刷新")
        refresh.clicked.connect(self.refresh_library)
        library_layout.addWidget(refresh)

        editor = QWidget()
        editor_layout = QVBoxLayout(editor)
        editor_layout.setContentsMargins(20, 16, 20, 16)
        title = QLabel("保存当前工作状态")
        font = title.font()
        font.setPointSize(16)
        font.setBold(True)
        title.setFont(font)
        editor_layout.addWidget(title)
        form = QFormLayout()
        self.name = QLineEdit()
        self.name.setPlaceholderText("例如：机器学习作业 - 第 3 周")
        self.scope = QComboBox()
        self.scope.addItem("当前虚拟桌面", CaptureScope.CURRENT_DESKTOP)
        self.scope.addItem("所有虚拟桌面", CaptureScope.ALL_DESKTOPS)
        self.status = QComboBox()
        self.status.addItem("暂时告一段落", WorkspaceStatus.PAUSED)
        self.status.addItem("已经完成", WorkspaceStatus.COMPLETED)
        form.addRow("名称", self.name)
        form.addRow("捕获范围", self.scope)
        form.addRow("状态", self.status)
        editor_layout.addLayout(form)
        editor_layout.addWidget(QLabel("上下文说明"))
        self.notes = QPlainTextEdit()
        self.notes.setPlaceholderText("记录下一步、资料来源或当时的思路。")
        editor_layout.addWidget(self.notes, 1)
        self.browser_status = QLabel()
        editor_layout.addWidget(self.browser_status)
        actions = QHBoxLayout()
        actions.addStretch()
        self.save_button = QPushButton("仅保存")
        self.save_button.clicked.connect(lambda: self.save_workspace(False))
        self.save_close_button = QPushButton("保存并关闭")
        self.save_close_button.clicked.connect(lambda: self.save_workspace(True))
        self.save_close_button.setDefault(True)
        actions.addWidget(self.save_button)
        actions.addWidget(self.save_close_button)
        editor_layout.addLayout(actions)
        self.detail = QLabel("选择左侧工作包可查看其最近状态。")
        self.detail.setWordWrap(True)
        editor_layout.addWidget(self.detail)

        splitter.addWidget(library_panel)
        splitter.addWidget(editor)
        splitter.setSizes([300, 780])
        self.setCentralWidget(splitter)
        self.statusBar().showMessage("就绪")

    def _build_tray(self) -> None:
        self.tray = QSystemTrayIcon(self._icon(QStyle.SP_ComputerIcon), self)
        menu = QMenu(self)
        show_action = menu.addAction("显示桌面工作包")
        show_action.triggered.connect(self._show_from_tray)
        menu.addSeparator()
        quit_action = menu.addAction("退出")
        quit_action.triggered.connect(QApplication.instance().quit)
        self.tray.setContextMenu(menu)
        self.tray.activated.connect(lambda reason: self._show_from_tray() if reason == QSystemTrayIcon.DoubleClick else None)
        self.tray.show()

    def _show_from_tray(self) -> None:
        self.showNormal()
        self.activateWindow()

    def _update_browser_status(self) -> None:
        clients = self.bridge.clients
        self.browser_status.setText("浏览器连接：" + ("；".join(clients) if clients else "未连接（仍可保存其他应用）"))

    def _start_task(self, function, *args, on_done=None, on_error=None, **kwargs) -> None:
        keep_alive(
            run_task(function, *args, on_done=on_done, on_error=on_error, **kwargs),
            self._tasks,
        )

    def _set_busy(self, busy: bool, text: str = "") -> None:
        self.save_button.setEnabled(not busy)
        self.save_close_button.setEnabled(not busy)
        if text:
            self.statusBar().showMessage(text)

    def refresh_library(self) -> None:
        self.config.library_path.mkdir(parents=True, exist_ok=True)
        self._start_task(
            list_packages, self.config.library_path,
            on_done=self._library_loaded, on_error=self._library_error,
        )

    def _library_loaded(self, packages) -> None:
        self.packages = packages
        self.library.clear()
        for package in self.packages:
            status = "完成" if package.manifest.status == WorkspaceStatus.COMPLETED else "暂停"
            self.library.addItem(f"{package.manifest.name}\n{status} · {package.manifest.updated_at[:16].replace('T', ' ')}")
        if self.packages:
            self.library.setCurrentRow(0)

    def _library_error(self, error: str) -> None:
        self.statusBar().showMessage(f"工作包库加载失败：{error}", 8000)

    def _show_package(self, row: int) -> None:
        if not 0 <= row < len(self.packages):
            return
        package = self.packages[row]
        revision = package.revision
        self.detail.setText(
            f"{package.path}\n最近修订包含 {len(revision.windows)} 个应用窗口、"
            f"{len(revision.browser_windows)} 个浏览器窗口，共 {len(package.manifest.revision_ids)} 次修订。"
        )

    def _selected(self) -> Optional[PackageContents]:
        row = self.library.currentRow()
        return self.packages[row] if 0 <= row < len(self.packages) else None

    def save_workspace(self, close_after: bool) -> None:
        name = self.name.text().strip()
        if not name:
            QMessageBox.warning(self, "缺少名称", "请先填写工作包名称。")
            return
        if self._saving:
            return
        self._saving = True
        scope = self.scope.currentData()
        self._set_busy(True, "正在捕获当前工作状态…")
        self._start_task(
            capture_workspace, scope, self.bridge,
            on_done=lambda captured: self._capture_finished(captured, name, close_after),
            on_error=self._capture_failed,
        )

    def _capture_failed(self, error: str) -> None:
        self._saving = False
        self._set_busy(False)
        QMessageBox.critical(self, "捕获失败", error)

    def _capture_finished(self, captured, name: str, close_after: bool) -> None:
        self._set_busy(False)
        dialog = CaptureDialog(captured, self)
        if dialog.exec() != QDialog.Accepted:
            self._saving = False
            return
        revision = WorkspaceRevision(
            scope=captured.scope, desktops=captured.desktops, monitors=captured.monitors,
            windows=captured.windows, browser_windows=captured.browser_windows,
            notes=self.notes.toPlainText(),
        )
        notes = self.notes.toPlainText()
        existing = next((item for item in self.packages if item.manifest.name == name), None)
        path = existing.path if existing else self.config.library_path / (_safe_filename(name) + ".wspack")
        status = self.status.currentData()
        close_terminals = False
        if close_after:
            terminal_resources = [
                item for item in revision.windows
                if item.enabled and (
                    item.kind == ResourceKind.TERMINAL
                    or item.metadata.get("terminal_degraded")
                )
            ]
            if terminal_resources:
                close_terminals = QMessageBox.warning(
                    self,
                    "是否关闭 Windows Terminal",
                    "关闭 Terminal 可能终止正在运行的任务。DeskPack 只能发送关闭请求，"
                    "并会保留 Terminal 自身的确认框。\n\n是否仍请求关闭？",
                    QMessageBox.Yes | QMessageBox.No,
                    QMessageBox.No,
                ) == QMessageBox.Yes

        def save_job():
            save_revision(path, name, revision, notes, status)
            loaded = load_package(path)
            return loaded, package_digest(path)

        self._set_busy(True, "正在保存工作包…")
        self._start_task(
            save_job,
            on_done=lambda result: self._save_finished(result, revision, close_after, close_terminals, path),
            on_error=self._save_failed,
        )

    def _save_failed(self, error: str) -> None:
        self._saving = False
        self._set_busy(False)
        QMessageBox.critical(self, "保存失败", error)

    def _save_finished(self, result, revision, close_after: bool, close_terminals: bool, path) -> None:
        loaded, digest = result
        self.config.trusted_packages[loaded.manifest.package_id] = digest
        save_config(self.config)
        if close_after:
            self._set_busy(True, "正在关闭已保存的窗口…")
            self._start_task(
                close_captured_resources, revision, self.bridge, close_terminals,
                on_done=lambda report: self._close_finished(report),
                on_error=self._close_failed,
            )
        else:
            self._saving = False
            self._set_busy(False)
            self.statusBar().showMessage(f"已保存到 {path}", 8000)
            self.refresh_library()

    def _close_failed(self, error: str) -> None:
        self._saving = False
        self._set_busy(False)
        QMessageBox.warning(self, "关闭窗口失败", f"工作包已保存，但关闭窗口时出错：{error}")
        self.refresh_library()

    def _close_finished(self, report) -> None:
        self._saving = False
        self._set_busy(False)
        skipped = [
            item for item in report.items
            if item.status in {"skipped", "failed", "missing"}
        ]
        detail = f"已保存；{len(report.items) - len(skipped)} 项已请求关闭。"
        if skipped:
            detail += f" {len(skipped)} 项未关闭（未保存内容或关闭失败）。"
        QMessageBox.information(self, "保存完成", detail)
        self.refresh_library()

    def restore_selected(self) -> None:
        package = self._selected()
        if not package:
            QMessageBox.information(self, "没有工作包", "请先在左侧选择一个工作包。")
            return
        if self._restoring or self._saving:
            return
        self._restoring = True
        self.restore_action.setEnabled(False)
        self.statusBar().showMessage("正在校验工作包…")
        self._start_task(
            package_digest, package.path,
            on_done=lambda digest: self._restore_digest_ready(package, digest),
            on_error=self._restore_failed,
        )

    def _restore_failed(self, error: str) -> None:
        self._restoring = False
        self.restore_action.setEnabled(True)
        QMessageBox.critical(self, "恢复失败", error)

    def _restore_digest_ready(self, package: PackageContents, digest: str) -> None:
        if self.config.trusted_packages.get(package.manifest.package_id) != digest:
            try:
                package = load_package(package.path, trusted=False)
            except Exception as exc:
                self._restore_failed(str(exc) or "工作包安全检查未通过")
                return
            programs = sorted({Path(item.executable).name for item in package.revision.windows if item.enabled})
            choice = QMessageBox.warning(
                self, "确认工作包来源",
                "这个工作包是外部导入的或保存后被修改。恢复会启动以下程序：\n"
                + "、".join(programs) + "\n\n确认信任当前文件并继续吗？",
                QMessageBox.Yes | QMessageBox.Cancel, QMessageBox.Cancel,
            )
            if choice != QMessageBox.Yes:
                self._restoring = False
                self.restore_action.setEnabled(True)
                return
            self.config.trusted_packages[package.manifest.package_id] = digest
            save_config(self.config)
        if not self._prepare_terminal_restore(package):
            self._restoring = False
            self.restore_action.setEnabled(True)
            return
        if not self._remap_missing_paths(package):
            self._restoring = False
            self.restore_action.setEnabled(True)
            return
        missing = preflight_missing_desktops(package.revision)
        desktop_policy = "ordinal"
        if missing:
            choice = QMessageBox.question(
                self, "目标桌面不存在",
                "以下桌面已不存在：" + "、".join(missing) + "。\n是否把这些窗口恢复到当前桌面？",
                QMessageBox.Yes | QMessageBox.Cancel, QMessageBox.Cancel,
            )
            if choice != QMessageBox.Yes:
                self._restoring = False
                self.restore_action.setEnabled(True)
                return
            desktop_policy = "current"
        self.statusBar().showMessage("正在恢复工作状态…")
        self._start_task(
            restore_workspace, package, desktop_policy, self.bridge,
            on_done=self._restore_finished,
            on_error=self._restore_failed,
        )

    def _restore_finished(self, report) -> None:
        self._restoring = False
        self.restore_action.setEnabled(True)
        self.statusBar().showMessage("恢复完成", 8000)
        failed = [item for item in report.items if item.status == "failed"]
        QMessageBox.information(self, "恢复完成", f"已处理 {len(report.items)} 项，失败 {len(failed)} 项。")

    def _prepare_terminal_restore(self, package: PackageContents) -> bool:
        resources = [
            item for item in package.revision.windows
            if item.enabled and item.kind == ResourceKind.TERMINAL
        ]
        if not resources:
            return True
        environment = inspect_terminal_environment()
        preflight = preflight_terminal_resources(resources, environment)
        if preflight.launcher_missing:
            QMessageBox.critical(self, "缺少 Windows Terminal", "本机未找到 wt.exe，无法恢复 Terminal。")
            return False
        if preflight.missing_profiles:
            if not environment.default_profile_guid:
                QMessageBox.critical(
                    self,
                    "Terminal Profile 缺失",
                    "以下 Profile 不存在，且本机没有默认 Profile："
                    + "、".join(preflight.missing_profiles),
                )
                return False
            if QMessageBox.question(
                self,
                "Terminal Profile 缺失",
                "以下 Profile 不存在：" + "、".join(preflight.missing_profiles)
                + "。\n是否改用本机默认 Profile？",
                QMessageBox.Yes | QMessageBox.Cancel,
                QMessageBox.Cancel,
            ) != QMessageBox.Yes:
                return False
            profile_names = {name.casefold() for name in environment.profiles.values()}
            default_guid = environment.default_profile_guid
            default_name = environment.profiles.get(default_guid.casefold(), "")
            for resource in resources:
                for tab in resource.terminal_tabs:
                    guid_exists = bool(
                        tab.profile_guid
                        and tab.profile_guid.casefold() in environment.profiles
                    )
                    name_exists = tab.profile_name.casefold() in profile_names
                    if not guid_exists and not name_exists:
                        tab.profile_guid = default_guid
                        tab.profile_name = default_name
        if preflight.missing_directories:
            choice = QMessageBox.question(
                self,
                "Terminal 目录缺失",
                "以下目录不存在：\n" + "\n".join(preflight.missing_directories)
                + "\n\n选择“是”逐个重新定位；选择“否”使用 Profile 默认目录。",
                QMessageBox.Yes | QMessageBox.No | QMessageBox.Cancel,
                QMessageBox.Cancel,
            )
            if choice == QMessageBox.Cancel:
                return False
            replacements = {}
            if choice == QMessageBox.Yes:
                for directory in preflight.missing_directories:
                    replacement = QFileDialog.getExistingDirectory(
                        self,
                        f"重新定位 Terminal 目录：{directory}",
                        str(Path.home()),
                    )
                    if not replacement:
                        return False
                    replacements[directory] = replacement
            for resource in resources:
                for tab in resource.terminal_tabs:
                    if tab.starting_directory in preflight.missing_directories:
                        tab.starting_directory = replacements.get(tab.starting_directory)
        return True

    def _remap_missing_paths(self, package: PackageContents) -> bool:
        for resource in package.revision.windows:
            if not resource.enabled:
                continue
            if resource.kind != ResourceKind.TERMINAL and not Path(resource.executable).is_file():
                replacement, _ = QFileDialog.getOpenFileName(
                    self, f"重新定位程序：{Path(resource.executable).name}",
                    str(Path.home()), "应用程序 (*.exe)",
                )
                if not replacement:
                    return False
                resource.executable = replacement
            if resource.file and not Path(resource.file.original_path).exists() and not resource.file.asset_path:
                replacement, _ = QFileDialog.getOpenFileName(
                    self, f"重新定位：{Path(resource.file.original_path).name}", str(Path.home())
                )
                if not replacement:
                    return QMessageBox.question(
                        self, "文件缺失", "未选择替代文件。是否仍继续恢复其他项目？",
                        QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
                    ) == QMessageBox.Yes
                resource.file.original_path = replacement
                resource.resource_uri = replacement
            elif resource.resource_uri and resource.kind.value in {"explorer", "vscode"} and not Path(resource.resource_uri).exists():
                replacement = QFileDialog.getExistingDirectory(
                    self, f"重新定位：{resource.resource_uri}", str(Path.home())
                )
                if not replacement:
                    return False
                resource.resource_uri = replacement
        return True

    def import_package(self) -> None:
        source, _ = QFileDialog.getOpenFileName(self, "导入工作包", str(Path.home()), "DeskPack 工作包 (*.wspack)")
        if not source:
            return
        try:
            loaded = load_package(Path(source), trusted=False)
        except Exception as exc:
            QMessageBox.critical(self, "无法导入", str(exc))
            return
        programs = sorted({Path(item.executable).name for item in loaded.revision.windows if item.enabled})
        if QMessageBox.question(
            self, "确认导入",
            "工作包元数据已通过安全检查。恢复时可能启动：\n" + "、".join(programs)
            + "\n\n是否导入并信任当前文件？",
            QMessageBox.Yes | QMessageBox.Cancel, QMessageBox.Cancel,
        ) != QMessageBox.Yes:
            return
        package_id = loaded.manifest.package_id
        target = self.config.library_path / Path(source).name
        if target.exists():
            target = self.config.library_path / f"{target.stem}-{package_id[:8]}.wspack"

        def import_job():
            shutil.copy2(source, target)
            return package_digest(target)

        self._start_task(
            import_job,
            on_done=lambda digest: self._import_finished(package_id, digest, target),
            on_error=self._import_failed,
        )

    def _import_failed(self, error: str) -> None:
        QMessageBox.critical(self, "导入失败", error)

    def _import_finished(self, package_id: str, digest: str, target) -> None:
        self.config.trusted_packages[package_id] = digest
        save_config(self.config)
        self.refresh_library()
        self.statusBar().showMessage(f"已导入 {target.name}", 8000)

    def register_browser(self) -> None:
        if not getattr(sys, "frozen", False):
            QMessageBox.information(self, "请使用 portable 版本", "开发环境不能注册 Python 解释器本身。请从 dist\\DeskPack 运行程序后再注册浏览器连接。")
            return
        try:
            manifests = register_native_host()
            QMessageBox.information(self, "注册完成", "Chrome 和 Edge 的浏览器连接已注册。请重新加载扩展或重启浏览器。")
        except Exception as exc:
            QMessageBox.critical(self, "注册失败", str(exc))

    def show_support_status(self) -> None:
        SupportStatusDialog(self.config, self).exec()

    def open_extension_directory(self) -> None:
        directory = Path(__file__).resolve().parents[2] / "browser_extension"
        if getattr(sys, "frozen", False):
            directory = Path(sys.executable).parent / "browser_extension"
            if not directory.exists():
                directory = Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent)) / "browser_extension"
        QDesktopServices.openUrl(directory.as_uri())

    def delete_selected(self) -> None:
        package = self._selected()
        if not package:
            return
        if QMessageBox.question(
            self, "删除工作包", f"确定删除“{package.manifest.name}”吗？此操作不会删除原始文件。",
            QMessageBox.Yes | QMessageBox.Cancel, QMessageBox.Cancel,
        ) != QMessageBox.Yes:
            return
        package.path.unlink()
        package.path.with_suffix(package.path.suffix + ".bak").unlink(missing_ok=True)
        self.config.trusted_packages.pop(package.manifest.package_id, None)
        save_config(self.config)
        self.refresh_library()

    def closeEvent(self, event: QCloseEvent) -> None:
        if self.config.minimize_to_tray and self.tray.isVisible():
            event.ignore()
            self.hide()
            self.tray.showMessage("桌面工作包", "程序仍在托盘运行，以保持浏览器连接。", QSystemTrayIcon.Information, 2500)
        else:
            event.accept()


def _safe_filename(name: str) -> str:
    cleaned = "".join("_" if char in '<>:"/\\|?*' else char for char in name).strip(" .")
    return cleaned[:100] or "未命名工作包"
