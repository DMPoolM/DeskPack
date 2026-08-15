from __future__ import annotations

import ctypes
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Tuple

import psutil
import pywintypes
import win32api
import win32con
import win32gui
import win32process

from .models import MonitorSnapshot, NormalizedRect, Rect


def enable_dpi_awareness() -> None:
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except (AttributeError, OSError):
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except (AttributeError, OSError):
            pass


@dataclass
class LiveWindow:
    hwnd: int
    title: str
    class_name: str
    executable: str
    argv: List[str]
    working_directory: Optional[str]
    rect: Rect
    show_state: str
    z_order: int


def _monitor_snapshot(handle: int) -> MonitorSnapshot:
    info = win32api.GetMonitorInfo(handle)
    left, top, right, bottom = info["Monitor"]
    wl, wt, wr, wb = info["Work"]
    try:
        dpi_x = ctypes.c_uint()
        dpi_y = ctypes.c_uint()
        ctypes.windll.shcore.GetDpiForMonitor(
            ctypes.c_void_p(int(handle)), 0, ctypes.byref(dpi_x), ctypes.byref(dpi_y)
        )
        dpi_value = dpi_x.value
    except (AttributeError, OSError, TypeError, ctypes.ArgumentError):
        dpi_value = 96
    return MonitorSnapshot(
        device_id=info.get("Device", str(handle)),
        bounds=Rect(left=left, top=top, right=right, bottom=bottom),
        work_area=Rect(left=wl, top=wt, right=wr, bottom=wb),
        dpi=dpi_value or 96,
        primary=bool(info.get("Flags", 0) & 1),
    )


def enumerate_monitors() -> List[MonitorSnapshot]:
    return [_monitor_snapshot(handle) for handle, _, _ in win32api.EnumDisplayMonitors()]


def monitor_for_window(hwnd: int, monitors: Iterable[MonitorSnapshot]) -> Optional[MonitorSnapshot]:
    handle = win32api.MonitorFromWindow(hwnd, win32con.MONITOR_DEFAULTTONEAREST)
    device = win32api.GetMonitorInfo(handle).get("Device", str(handle))
    return next((item for item in monitors if item.device_id == device), None)


def normalize_rect(rect: Rect, monitor: MonitorSnapshot) -> NormalizedRect:
    area = monitor.work_area
    return NormalizedRect(
        left=(rect.left - area.left) / area.width,
        top=(rect.top - area.top) / area.height,
        width=rect.width / area.width,
        height=rect.height / area.height,
    )


def _dpi_scale(dpi: int) -> float:
    return (dpi / 96.0) if dpi and dpi > 0 else 1.0


def rect_to_dip(rect: Rect, dpi: int) -> Rect:
    """物理像素(per-monitor DPI aware 的 GetWindowRect)换算为 DIP。"""
    scale = _dpi_scale(dpi)
    return Rect(
        left=round(rect.left / scale), top=round(rect.top / scale),
        right=round(rect.right / scale), bottom=round(rect.bottom / scale),
    )


def rect_to_physical(rect: Rect, dpi: int) -> Rect:
    """DIP 换算为物理像素,用于 SetWindowPos 等原生调用。"""
    scale = _dpi_scale(dpi)
    return Rect(
        left=round(rect.left * scale), top=round(rect.top * scale),
        right=round(rect.right * scale), bottom=round(rect.bottom * scale),
    )


def denormalize_rect(normalized: NormalizedRect, monitor: MonitorSnapshot) -> Rect:
    area = monitor.work_area
    width = max(160, round(normalized.width * area.width))
    height = max(120, round(normalized.height * area.height))
    left = round(area.left + normalized.left * area.width)
    top = round(area.top + normalized.top * area.height)
    left = min(max(left, area.left), area.right - 80)
    top = min(max(top, area.top), area.bottom - 40)
    return Rect(left=left, top=top, right=left + width, bottom=top + height)


def _process_details(hwnd: int) -> Tuple[str, List[str], Optional[str]]:
    try:
        _, pid = win32process.GetWindowThreadProcessId(hwnd)
        process = psutil.Process(pid)
        executable = process.exe()
        command = process.cmdline()
        argv = command[1:] if command else []
        try:
            cwd = process.cwd()
        except (psutil.AccessDenied, OSError):
            cwd = None
        return executable, argv, cwd
    except (psutil.Error, OSError, PermissionError):
        return "", [], None


def enumerate_windows() -> List[LiveWindow]:
    windows: List[LiveWindow] = []

    def callback(hwnd: int, _: object) -> bool:
        # 单个窗口在枚举期间销毁或权限不足时不能中断整个枚举。
        try:
            if not win32gui.IsWindowVisible(hwnd) or win32gui.GetParent(hwnd):
                return True
            title = win32gui.GetWindowText(hwnd).strip()
            if not title or win32gui.GetWindowLong(hwnd, win32con.GWL_EXSTYLE) & win32con.WS_EX_TOOLWINDOW:
                return True
            left, top, right, bottom = win32gui.GetWindowRect(hwnd)
            if right - left < 40 or bottom - top < 40:
                return True
            executable, argv, cwd = _process_details(hwnd)
            if not executable:
                return True
            placement = win32gui.GetWindowPlacement(hwnd)
            state = "maximized" if placement[1] == win32con.SW_SHOWMAXIMIZED else "minimized" if placement[1] == win32con.SW_SHOWMINIMIZED else "normal"
            windows.append(LiveWindow(
                hwnd=hwnd, title=title, class_name=win32gui.GetClassName(hwnd),
                executable=executable, argv=argv, working_directory=cwd,
                rect=Rect(left=left, top=top, right=right, bottom=bottom),
                show_state=state, z_order=len(windows),
            ))
        except (win32gui.error, OSError, pywintypes.error):
            pass
        return True

    win32gui.EnumWindows(callback, None)
    return windows


def place_window(hwnd: int, rect: Rect, state: str = "normal") -> None:
    win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
    win32gui.SetWindowPos(
        hwnd, 0, rect.left, rect.top, rect.width, rect.height,
        win32con.SWP_NOACTIVATE | win32con.SWP_NOZORDER,
    )
    if state == "maximized":
        win32gui.ShowWindow(hwnd, win32con.SW_MAXIMIZE)
    elif state == "minimized":
        win32gui.ShowWindow(hwnd, win32con.SW_MINIMIZE)


def close_window(hwnd: int) -> None:
    win32gui.PostMessage(hwnd, win32con.WM_CLOSE, 0, 0)
