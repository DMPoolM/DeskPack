from __future__ import annotations

import os
from pathlib import Path
from typing import Dict

import pythoncom
import win32com.client

from .models import ResourceKind
from .office_adapter import OfficeSnapshot, match_office_window
from .platform_win import LiveWindow


BROWSER_EXECUTABLES = {"msedge.exe": "edge", "chrome.exe": "chrome"}


def explorer_locations() -> Dict[int, str]:
    locations: Dict[int, str] = {}
    try:
        pythoncom.CoInitialize()
        for window in win32com.client.Dispatch("Shell.Application").Windows():
            try:
                path = window.Document.Folder.Self.Path
                if path:
                    locations[int(window.HWND)] = str(path)
            except Exception:
                continue
    except Exception:
        pass
    return locations


def classify_window(
    window: LiveWindow,
    explorers: Dict[int, str],
    office: OfficeSnapshot,
) -> Dict[str, object]:
    executable_name = Path(window.executable).name.lower()
    if executable_name in BROWSER_EXECUTABLES:
        return {"skip": True, "browser": BROWSER_EXECUTABLES[executable_name]}
    if executable_name == "explorer.exe" and window.hwnd in explorers:
        path = explorers[window.hwnd]
        return {"kind": ResourceKind.EXPLORER, "uri": path, "file": None}
    office_match = match_office_window(window, office)
    if office_match is not None:
        return office_match
    if executable_name in {"code.exe", "code-insiders.exe"}:
        folders = [arg for arg in window.argv if not arg.startswith("-") and Path(arg).exists()]
        uri = folders[-1] if folders else None
        return {"kind": ResourceKind.VSCODE, "uri": uri}
    return {"kind": ResourceKind.GENERIC}
