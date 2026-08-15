from __future__ import annotations

import ntpath
import subprocess
import time
from pathlib import Path
from typing import Dict, List, Optional, Sequence

from .browser_bridge import BrowserBridge
from .models import ResourceKind, RestoreItemResult, RestoreReport, WindowResource, WorkspaceRevision
from .office_adapter import collect_office_documents, find_open_office_hwnd
from .package_io import PackageContents, materialize_file
from .platform_win import LiveWindow, close_window, denormalize_rect, enumerate_monitors, enumerate_windows, place_window
from .terminal_adapter import (
    build_terminal_commands,
    focus_terminal_resource,
    inspect_terminal_environment,
    is_terminal_window,
    launch_terminal_resource,
    load_current_terminal_snapshot,
    match_terminal_windows,
)
from .virtual_desktops import VirtualDesktopService


def _live_matches(resource: WindowResource, live: LiveWindow) -> bool:
    if Path(resource.executable).name.lower() != Path(live.executable).name.lower():
        return False
    if resource.resource_uri:
        target = ntpath.normcase(resource.resource_uri).rstrip("\\/")
        if any(ntpath.normcase(arg).rstrip("\\/") == target for arg in live.argv):
            return True
        return Path(resource.resource_uri).name.casefold() in live.title.casefold()
    return resource.title.casefold() == live.title.casefold()


def preflight_missing_desktops(revision: WorkspaceRevision) -> List[str]:
    virtual = VirtualDesktopService()
    missing = []
    for resource in revision.windows:
        if resource.enabled and not virtual.resolve(resource.desktop_guid, resource.desktop_ordinal):
            label = resource.desktop_name or f"桌面 {resource.desktop_ordinal}"
            if label not in missing:
                missing.append(label)
    return missing


def restore_workspace(package: PackageContents, desktop_policy: str = "ordinal", bridge: BrowserBridge = None) -> RestoreReport:
    report = RestoreReport()
    virtual = VirtualDesktopService()
    monitors = enumerate_monitors()
    live_windows = enumerate_windows()
    office = collect_office_documents()
    terminal_environment = inspect_terminal_environment()
    terminal_snapshot = load_current_terminal_snapshot()
    terminal_matches = match_terminal_windows(
        [item for item in live_windows if is_terminal_window(item)],
        terminal_snapshot,
        monitors,
    )
    for resource in sorted(package.revision.windows, key=lambda item: item.z_order, reverse=True):
        if not resource.enabled:
            continue
        label = resource.resource_uri or resource.title
        live = None
        reused = False
        try:
            if resource.kind == ResourceKind.TERMINAL:
                if not terminal_environment.launcher:
                    raise OSError("本机未找到 Windows Terminal (wt.exe)")
                window_name, _ = build_terminal_commands(
                    resource,
                    package.manifest.package_id,
                    terminal_environment.profiles,
                )
                existing_hwnd = next(
                    (
                        hwnd for hwnd, state in terminal_matches.items()
                        if state.window_name == window_name
                    ),
                    None,
                )
                live = next(
                    (item for item in live_windows if item.hwnd == existing_hwnd),
                    None,
                )
                reused = live is not None
                persisted_named_window = any(
                    state.window_name == window_name
                    for state in terminal_snapshot.windows
                )
                if (
                    not reused
                    and persisted_named_window
                    and terminal_snapshot.warnings
                ):
                    raise RuntimeError(
                        "同名 Terminal 窗口状态无法可靠定位；为避免重复标签，未执行恢复"
                    )
                if reused:
                    focus_terminal_resource(
                        resource,
                        package.manifest.package_id,
                        Path(terminal_environment.launcher),
                    )
                if not live:
                    old_hwnds = {item.hwnd for item in live_windows}
                    launch_terminal_resource(
                        resource,
                        package.manifest.package_id,
                        Path(terminal_environment.launcher),
                        terminal_environment.profiles,
                    )
                    for _ in range(30):
                        time.sleep(0.1)
                        current_windows = enumerate_windows()
                        live = next(
                            (
                                item for item in current_windows
                                if item.hwnd not in old_hwnds and is_terminal_window(item)
                            ),
                            None,
                        )
                        if live:
                            live_windows = current_windows
                            break
            else:
                office_hwnd = None
                if resource.office_app and resource.resource_uri:
                    office_hwnd = find_open_office_hwnd(
                        office, resource.office_app, resource.resource_uri
                    )
                live = next(
                    (
                        item
                        for item in live_windows
                        if item.hwnd == office_hwnd or _live_matches(resource, item)
                    ),
                    None,
                )
                reused = live is not None
                if not live:
                    old_hwnds = {item.hwnd for item in live_windows}
                    target_file = materialize_file(package, resource.file) if resource.file else None
                    argv = list(resource.argv)
                    if target_file:
                        argv = [str(target_file)]
                    elif resource.resource_uri and resource.kind.value == "explorer":
                        argv = [resource.resource_uri]
                    subprocess.Popen(
                        [resource.executable, *argv], cwd=resource.working_directory or None,
                        shell=False, close_fds=True,
                    )
                    executable_name = Path(resource.executable).name.lower()
                    for _ in range(30):
                        time.sleep(0.1)
                        current_windows = enumerate_windows()
                        fresh = [
                            item for item in current_windows
                            if item.hwnd not in old_hwnds
                            and Path(item.executable).name.lower() == executable_name
                        ]
                        live = next(
                            (item for item in fresh if _live_matches(resource, item)),
                            None,
                        )
                        if live:
                            live_windows = current_windows
                            break
                        if len(fresh) == 1:
                            # 只有唯一的新窗口时沿用原行为;存在多个时宁可继续等待
                            # 精确匹配,也不把位置套到无关窗口上。
                            live = fresh[0]
                            live_windows = current_windows
                            break
            if live:
                desktop = virtual.resolve(resource.desktop_guid, resource.desktop_ordinal)
                if desktop_policy == "current":
                    desktop = virtual.current()
                if desktop:
                    virtual.move_window(live.hwnd, desktop)
                monitor = next((item for item in monitors if item.device_id == resource.monitor_device), None)
                monitor = monitor or next((item for item in monitors if item.primary), monitors[0] if monitors else None)
                rect = denormalize_rect(resource.normalized_rect, monitor) if resource.normalized_rect and monitor else resource.rect
                place_window(live.hwnd, rect, resource.show_state)
                report.items.append(RestoreItemResult(resource_id=resource.resource_id, label=label, status="reused" if reused else "opened"))
            else:
                report.items.append(RestoreItemResult(resource_id=resource.resource_id, label=label, status="failed", detail="启动后未找到窗口"))
        except (OSError, ValueError, RuntimeError) as exc:
            report.items.append(RestoreItemResult(
                resource_id=resource.resource_id,
                label=label,
                status="failed",
                detail=str(exc),
            ))
    if bridge and bridge.available and package.revision.browser_windows:
        report.items.extend(bridge.restore(package.revision.browser_windows))
    return report.finish()


def close_captured_resources(
    revision: WorkspaceRevision,
    bridge: BrowserBridge = None,
    close_terminals: bool = False,
) -> RestoreReport:
    report = RestoreReport()
    live_windows = enumerate_windows()
    office = collect_office_documents()
    for resource in revision.windows:
        if not resource.enabled:
            continue
        label = resource.resource_uri or resource.title
        try:
            if resource.unsaved:
                report.items.append(RestoreItemResult(resource_id=resource.resource_id, label=label, status="skipped", detail="有未保存内容"))
                continue
            if resource.kind == ResourceKind.TERMINAL or resource.metadata.get("terminal_degraded"):
                if not close_terminals:
                    report.items.append(RestoreItemResult(
                        resource_id=resource.resource_id,
                        label=label,
                        status="skipped",
                        detail="Terminal 默认保留",
                    ))
                    continue
                captured_hwnd = resource.metadata.get("hwnd")
                live = next(
                    (
                        item for item in live_windows
                        if item.hwnd == captured_hwnd and is_terminal_window(item)
                    ),
                    None,
                )
                if live:
                    close_window(live.hwnd)
                    report.items.append(RestoreItemResult(
                        resource_id=resource.resource_id,
                        label=label,
                        status="close_requested",
                        detail="已发送关闭请求；运行任务是否终止由 Terminal 确认",
                    ))
                else:
                    report.items.append(RestoreItemResult(
                        resource_id=resource.resource_id,
                        label=label,
                        status="missing",
                    ))
                continue
            office_hwnd = None
            if resource.office_app and resource.resource_uri:
                office_hwnd = find_open_office_hwnd(
                    office, resource.office_app, resource.resource_uri
                )
            live = next(
                (
                    item
                    for item in live_windows
                    if item.hwnd == office_hwnd or _live_matches(resource, item)
                ),
                None,
            )
            if live:
                close_window(live.hwnd)
                report.items.append(RestoreItemResult(resource_id=resource.resource_id, label=label, status="closed"))
            else:
                report.items.append(RestoreItemResult(resource_id=resource.resource_id, label=label, status="missing"))
        except (OSError, ValueError, RuntimeError) as exc:
            report.items.append(RestoreItemResult(
                resource_id=resource.resource_id,
                label=label,
                status="failed",
                detail=str(exc),
            ))
    if bridge and bridge.available:
        report.items.extend(bridge.close(revision.browser_windows))
    return report.finish()
