# -*- mode: python ; coding: utf-8 -*-
import sys
from pathlib import Path

from PyInstaller.utils.win32.versioninfo import (
    VSVersionInfo, FixedFileInfo, StringFileInfo, StringTable,
    StringStruct, VarFileInfo, VarStruct,
)

# 版本单一来源:deskpack.__version__(src\deskpack\__init__.py)。
sys.path.insert(0, str(Path(SPECPATH) / "src"))
from deskpack import __version__  # noqa: E402

root = Path(SPECPATH)
prefix = Path(sys.prefix)
conda_bin = prefix / "Library" / "bin"


def _runtime_dlls():
    """conda 环境下的运行时 DLL 按当前解释器前缀动态查找,非 conda 环境返回空。"""
    if not conda_bin.is_dir():
        return []
    patterns = (
        "ffi.dll", "libbz2.dll", "libcrypto-*-x64.dll", "libexpat.dll",
        "liblzma.dll", "libssl-*-x64.dll",
    )
    found = []
    for pattern in patterns:
        found.extend(conda_bin.glob(pattern))
    return [(str(item), ".") for item in found]


def _version_tuple(value: str) -> tuple:
    parts = [int(part) for part in str(value).split(".")[:4]]
    while len(parts) < 4:
        parts.append(0)
    return tuple(parts)


version_tuple = _version_tuple(__version__)
version_info = VSVersionInfo(
    ffi=FixedFileInfo(
        filevers=version_tuple, prodvers=version_tuple, mask=0x3F,
        flags=0x0, OS=0x40004, fileType=0x1, subtype=0x0, date=(0, 0),
    ),
    kids=[
        StringFileInfo([
            StringTable("080404b0", [
                StringStruct("CompanyName", "DeskPack"),
                StringStruct("FileDescription", "桌面工作包 DeskPack"),
                StringStruct("FileVersion", __version__),
                StringStruct("InternalName", "DeskPack"),
                StringStruct("OriginalFilename", "DeskPack.exe"),
                StringStruct("ProductName", "DeskPack"),
                StringStruct("ProductVersion", __version__),
            ]),
        ]),
        VarFileInfo([VarStruct("Translation", [2052, 1200])]),
    ],
)

a = Analysis(
    [str(root / "launcher.py")],
    pathex=[str(root / "src")],
    binaries=_runtime_dlls(),
    datas=[
        (str(root / "browser_extension"), "browser_extension"),
        (str(root / "assets" / "deskpack.ico"), "assets"),
    ],
    hiddenimports=["pyvda", "pythoncom", "win32com.client"],
    hookspath=[],
    runtime_hooks=[],
    excludes=[
        "PyQt6", "PyQt5", "PySide2", "IPython", "matplotlib", "numpy",
        "pytest", "tkinter", "PIL", "jedi", "zmq",
    ],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz, a.scripts, [], exclude_binaries=True, name="DeskPack",
    debug=False, bootloader_ignore_signals=False, strip=False, upx=True,
    console=False, disable_windowed_traceback=False,
    icon=str(root / "assets" / "deskpack.ico"),
    version=version_info,
)
coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=True, name="DeskPack")
