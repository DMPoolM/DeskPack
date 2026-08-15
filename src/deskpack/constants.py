from __future__ import annotations

import os
from pathlib import Path


APP_NAME = "DeskPack"
APP_DISPLAY_NAME = "桌面工作包"
SCHEMA_VERSION = 2
SUPPORTED_SCHEMA_VERSIONS = {1, SCHEMA_VERSION}
MAX_REVISIONS = 10
NATIVE_HOST_NAME = "com.deskpack.browser"
EXTENSION_ID = "kfbdhhnopmcncfndjenmjblagnnfcdad"
ALLOWED_EXTENSION_ORIGIN = f"chrome-extension://{EXTENSION_ID}/"

LOCAL_DATA_DIR = Path(os.environ.get("LOCALAPPDATA", Path.home())) / APP_NAME
CONFIG_PATH = LOCAL_DATA_DIR / "config.json"
DEFAULT_LIBRARY_DIR = Path.home() / "Documents" / APP_NAME
WORK_DIR = LOCAL_DATA_DIR / "work"
PIPE_PREFIX = r"\\.\pipe\DeskPack"

HIGH_RISK_EXECUTABLES = {
    "cmd.exe",
    "powershell.exe",
    "pwsh.exe",
    "wscript.exe",
    "cscript.exe",
    "mshta.exe",
    "rundll32.exe",
    "regsvr32.exe",
}
