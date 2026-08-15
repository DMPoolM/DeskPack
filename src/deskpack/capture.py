from __future__ import annotations

from typing import List

from .adapters import classify_window, explorer_locations
from .browser_bridge import BrowserBridge
from .models import CapturedWorkspace, CaptureScope, WindowResource
from .office_adapter import collect_office_documents
from .platform_win import enumerate_monitors, enumerate_windows, monitor_for_window, normalize_rect
from .terminal_adapter import (
    is_terminal_window,
    load_current_terminal_snapshot,
    match_terminal_windows,
)
from .virtual_desktops import VirtualDesktopService


IGNORED_EXECUTABLES = {
    "deskpack.exe", "shellexperiencehost.exe", "searchhost.exe", "startmenuexperiencehost.exe",
    "textinputhost.exe", "applicationframehost.exe", "systemsettings.exe",
}


def capture_workspace(scope: CaptureScope, bridge: BrowserBridge = None) -> CapturedWorkspace:
    virtual = VirtualDesktopService()
    desktops = virtual.desktops()
    current = virtual.current()
    monitors = enumerate_monitors()
    explorers = explorer_locations()
    office = collect_office_documents()
    live_windows = enumerate_windows()
    terminal_snapshot = load_current_terminal_snapshot()
    terminal_windows = [window for window in live_windows if is_terminal_window(window)]
    terminal_matches = match_terminal_windows(terminal_windows, terminal_snapshot, monitors)
    resources: List[WindowResource] = []
    browser_hwnds = []
    for window in live_windows:
        if window.executable.rsplit("\\", 1)[-1].lower() in IGNORED_EXECUTABLES:
            continue
        desktop = virtual.desktop_for_window(window.hwnd)
        if is_terminal_window(window):
            terminal_state = terminal_matches.get(window.hwnd)
            if terminal_state is not None:
                metadata = {
                    "kind": "terminal",
                    "terminal_tabs": terminal_state.tabs,
                    "capture_warnings": terminal_snapshot.warnings,
                }
            else:
                metadata = {
                    "kind": "generic",
                    "capture_warnings": [
                        *terminal_snapshot.warnings,
                        "Terminal 状态无法与窗口唯一匹配，将按普通窗口保存",
                    ],
                    "metadata": {"terminal_degraded": True},
                }
        else:
            metadata = classify_window(window, explorers, office)
        if metadata.get("skip"):
            monitor = monitor_for_window(window.hwnd, monitors)
            browser_hwnds.append({
                "hwnd": window.hwnd, "browser": metadata.get("browser"),
                "title": window.title, "rect": window.rect.model_dump(),
                "dpi": monitor.dpi if monitor else 96,
                "desktop": desktop.model_dump() if desktop else {},
                "z_order": window.z_order,
            })
            continue
        if scope == CaptureScope.CURRENT_DESKTOP and (not desktop or desktop.guid != current.guid):
            continue
        desktop = desktop or current
        monitor = monitor_for_window(window.hwnd, monitors)
        resource = WindowResource(
            title=window.title, class_name=window.class_name,
            executable=window.executable, argv=window.argv,
            working_directory=window.working_directory,
            rect=window.rect, show_state=window.show_state, z_order=window.z_order,
            desktop_guid=desktop.guid if desktop else "",
            desktop_name=desktop.name if desktop else "",
            desktop_ordinal=desktop.ordinal if desktop else 1,
            monitor_device=monitor.device_id if monitor else "",
            normalized_rect=normalize_rect(window.rect, monitor) if monitor else None,
            kind=metadata.get("kind"), resource_uri=metadata.get("uri"),
            file=metadata.get("file"), unsaved=bool(metadata.get("unsaved", False)),
            office_app=metadata.get("office_app"),
            terminal_tabs=metadata.get("terminal_tabs", []),
            capture_warnings=metadata.get("capture_warnings", []),
            metadata={"hwnd": window.hwnd, **metadata.get("metadata", {})},
        )
        resources.append(resource)
    browser_windows = bridge.capture(browser_hwnds, scope, current.guid) if bridge and bridge.available else []
    capture_warnings = []
    if browser_hwnds and not browser_windows:
        capture_warnings.append(
            "浏览器未连接或未响应，检测到的浏览器窗口和标签页未保存"
        )
    return CapturedWorkspace(
        scope=scope, desktops=desktops, monitors=monitors,
        windows=resources, browser_windows=browser_windows,
        capture_warnings=capture_warnings,
    )
