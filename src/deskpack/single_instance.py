"""单实例互斥:防止多个 DeskPack 实例同时运行、抢占命名管道并堆积托盘图标。"""
from __future__ import annotations

import win32api
import win32con
import win32event
import winerror

MUTEX_NAME = "Local\\DeskPack-SingleInstance"
WINDOW_TITLE = "桌面工作包"

_mutex_handle = None


def try_become_primary(mutex_name: str = MUTEX_NAME) -> bool:
    """尝试取得单实例所有权;已有实例在运行时返回 False。

    互斥句柄在进程退出时由系统自动释放。
    """
    global _mutex_handle
    _mutex_handle = win32event.CreateMutex(None, False, mutex_name)
    if not _mutex_handle:
        return True  # 创建失败时宁可放行,不要因互斥锁问题阻断启动
    if win32api.GetLastError() == winerror.ERROR_ALREADY_EXISTS:
        win32api.CloseHandle(_mutex_handle)
        _mutex_handle = None
        return False
    return True


def activate_existing_window(title: str = WINDOW_TITLE) -> bool:
    """按窗口标题找到已运行实例的主窗口并恢复显示。"""
    import win32gui

    hwnd = win32gui.FindWindow(None, title)
    if not hwnd:
        return False
    try:
        win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
        win32gui.SetForegroundWindow(hwnd)
    except win32gui.error:
        return False
    return True
