from __future__ import annotations

import json
import os
import struct
import sys
import threading
import time
from pathlib import Path
from typing import Any, Dict, Optional

import psutil
import pywintypes
import win32con
import win32file
import win32pipe
import win32security

from .constants import ALLOWED_EXTENSION_ORIGIN, EXTENSION_ID, NATIVE_HOST_NAME, PIPE_PREFIX

PIPE_NAME = PIPE_PREFIX + "-browser"


def read_frame(stream) -> Optional[Dict[str, Any]]:
    length_data = stream.read(4)
    if not length_data or len(length_data) != 4:
        return None
    length = struct.unpack("<I", length_data)[0]
    if length > 16 * 1024 * 1024:
        raise ValueError("native message is too large")
    payload = stream.read(length)
    if len(payload) != length:
        return None
    return json.loads(payload.decode("utf-8"))


def write_frame(stream, message: Dict[str, Any]) -> None:
    payload = json.dumps(message, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    stream.write(struct.pack("<I", len(payload)))
    stream.write(payload)
    stream.flush()


def _pipe_wait(handle, needed: int, deadline: Optional[float]) -> bool:
    """PeekNamedPipe 轮询,等够 needed 字节;对端断开或超时返回 False。"""
    while True:
        try:
            _, available, _ = win32pipe.PeekNamedPipe(handle, 0)
        except pywintypes.error:
            return False
        if available >= needed:
            return True
        if deadline is not None and time.monotonic() >= deadline:
            return False
        time.sleep(0.02)


def _pipe_read(handle, timeout: Optional[float] = None) -> Optional[Dict[str, Any]]:
    deadline = None if timeout is None else time.monotonic() + timeout
    if not _pipe_wait(handle, 4, deadline):
        return None
    header = win32file.ReadFile(handle, 4)[1]
    if not header:
        return None
    length = struct.unpack("<I", header)[0]
    if length > 16 * 1024 * 1024:
        raise ValueError("pipe message is too large")
    if not _pipe_wait(handle, length, deadline):
        return None
    chunks = bytearray()
    while len(chunks) < length:
        chunks.extend(win32file.ReadFile(handle, length - len(chunks))[1])
    return json.loads(bytes(chunks).decode("utf-8"))


def _pipe_write(handle, message: Dict[str, Any]) -> None:
    payload = json.dumps(message, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    win32file.WriteFile(handle, struct.pack("<I", len(payload)) + payload)


def run_native_host() -> int:
    first = read_frame(sys.stdin.buffer)
    if not first or first.get("type") != "hello":
        return 2
    try:
        win32pipe.WaitNamedPipe(PIPE_NAME, 3000)
        pipe = win32file.CreateFile(
            PIPE_NAME, win32con.GENERIC_READ | win32con.GENERIC_WRITE, 0, None,
            win32con.OPEN_EXISTING, 0, None,
        )
    except pywintypes.error:
        write_frame(sys.stdout.buffer, {"type": "result", "ok": False, "error": "DeskPack 未运行"})
        return 3
    try:
        _pipe_write(pipe, first)
        write_frame(sys.stdout.buffer, {"type": "host_status", "ok": True})
        while True:
            request = _pipe_read(pipe)
            if request is None:
                break
            write_frame(sys.stdout.buffer, request)
            response = read_frame(sys.stdin.buffer)
            if response is None:
                break
            _pipe_write(pipe, response)
    except (BrokenPipeError, OSError, pywintypes.error, ValueError):
        return 4
    finally:
        win32file.CloseHandle(pipe)
    return 0


def invoked_by_browser() -> bool:
    if any(argument.rstrip("/") == ALLOWED_EXTENSION_ORIGIN.rstrip("/") for argument in sys.argv[1:]):
        return True
    try:
        return psutil.Process(os.getppid()).name().lower() in {"chrome.exe", "msedge.exe"}
    except psutil.Error:
        return False


def _host_executable() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable)
    return Path(sys.executable)


def register_native_host(app_executable: Optional[Path] = None) -> Dict[str, Path]:
    import winreg

    executable = Path(app_executable or _host_executable()).resolve()
    host_dir = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "DeskPack" / "native-host"
    host_dir.mkdir(parents=True, exist_ok=True)
    manifests: Dict[str, Path] = {}
    registry_roots = {
        "chrome": r"Software\Google\Chrome\NativeMessagingHosts",
        "edge": r"Software\Microsoft\Edge\NativeMessagingHosts",
    }
    for browser, registry_root in registry_roots.items():
        manifest_path = host_dir / f"{NATIVE_HOST_NAME}.{browser}.json"
        manifest_path.write_text(json.dumps({
            "name": NATIVE_HOST_NAME,
            "description": "DeskPack browser relay",
            "path": str(executable),
            "type": "stdio",
            "allowed_origins": [ALLOWED_EXTENSION_ORIGIN],
        }, ensure_ascii=False, indent=2), encoding="utf-8")
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, registry_root + "\\" + NATIVE_HOST_NAME) as key:
            winreg.SetValueEx(key, "", 0, winreg.REG_SZ, str(manifest_path))
        manifests[browser] = manifest_path
    return manifests


def current_user_security_attributes():
    token = win32security.OpenProcessToken(win32api.GetCurrentProcess(), win32con.TOKEN_QUERY)
    sid = win32security.GetTokenInformation(token, win32security.TokenUser)[0]
    descriptor = win32security.SECURITY_DESCRIPTOR()
    dacl = win32security.ACL()
    dacl.AddAccessAllowedAce(win32security.ACL_REVISION, win32con.GENERIC_READ | win32con.GENERIC_WRITE, sid)
    descriptor.SetSecurityDescriptorDacl(1, dacl, 0)
    attributes = pywintypes.SECURITY_ATTRIBUTES()
    attributes.SECURITY_DESCRIPTOR = descriptor
    return attributes


# Imported late above on purpose in frozen native-host mode.
import win32api
