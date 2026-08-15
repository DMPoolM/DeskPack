from __future__ import annotations

import json
import ntpath
import os
import re
import shutil
import subprocess
import time
from pathlib import Path
from typing import Callable, Dict, List, Mapping, Optional, Sequence, Tuple
from uuid import UUID

import pywintypes
from pydantic import BaseModel, Field

from .models import ResourceKind, TerminalTabSnapshot, WindowResource
from .platform_win import LiveWindow, monitor_for_window
from .models import MonitorSnapshot


TERMINAL_PACKAGE = "Microsoft.WindowsTerminal_8wekyb3d8bbwe"
POWERSHELL_MARKER_BEGIN = "# DeskPack Terminal CWD BEGIN"
POWERSHELL_MARKER_END = "# DeskPack Terminal CWD END"
STATE_STALE_SECONDS = 6 * 60


class TerminalIntegrationError(RuntimeError):
    pass


class TerminalProfileMissing(RuntimeError):
    pass


class TerminalWindowState(BaseModel):
    window_name: str = ""
    tabs: List[TerminalTabSnapshot] = Field(default_factory=list)
    initial_position: Optional[Tuple[int, int]] = None
    initial_size: Optional[Tuple[int, int]] = None


class TerminalStateSnapshot(BaseModel):
    windows: List[TerminalWindowState] = Field(default_factory=list)
    profiles: Dict[str, str] = Field(default_factory=dict)
    warnings: List[str] = Field(default_factory=list)


class TerminalEnvironment(BaseModel):
    launcher: Optional[str] = None
    profiles: Dict[str, str] = Field(default_factory=dict)
    default_profile_guid: Optional[str] = None
    persistence_enabled: bool = False
    settings_error: str = ""


class TerminalPreflight(BaseModel):
    launcher_missing: bool = False
    missing_profiles: List[str] = Field(default_factory=list)
    missing_directories: List[str] = Field(default_factory=list)


def terminal_settings_path(local_app_data: Optional[Path] = None) -> Path:
    root = Path(local_app_data or os.environ.get("LOCALAPPDATA", Path.home()))
    return root / "Packages" / TERMINAL_PACKAGE / "LocalState" / "settings.json"


def terminal_state_path(local_app_data: Optional[Path] = None) -> Path:
    return terminal_settings_path(local_app_data).with_name("state.json")


def terminal_launcher_path(local_app_data: Optional[Path] = None) -> Path:
    root = Path(local_app_data or os.environ.get("LOCALAPPDATA", Path.home()))
    return root / "Microsoft" / "WindowsApps" / "wt.exe"


def load_current_terminal_snapshot() -> TerminalStateSnapshot:
    return load_terminal_snapshot(terminal_settings_path(), terminal_state_path())


def is_terminal_window(window: LiveWindow) -> bool:
    executable = Path(window.executable).name.casefold()
    return (
        executable in {"windowsterminal.exe", "wt.exe"}
        or window.class_name.casefold() == "cascadia_hosting_window_class"
    )


def inspect_terminal_environment(
    settings_path: Optional[Path] = None,
    launcher_path: Optional[Path] = None,
) -> TerminalEnvironment:
    settings_file = Path(settings_path) if settings_path else terminal_settings_path()
    launcher_file = Path(launcher_path) if launcher_path else terminal_launcher_path()
    try:
        launcher_available = launcher_file.is_file()
    except OSError:
        launcher_available = False
    if launcher_available:
        launcher = str(launcher_file)
    else:
        resolved = shutil.which("wt.exe") or shutil.which("wt")
        launcher = str(Path(resolved)) if resolved else None
    try:
        settings = json.loads(settings_file.read_text(encoding="utf-8-sig"))
        if not isinstance(settings, dict):
            raise ValueError("settings must be an object")
    except (OSError, UnicodeDecodeError, json.JSONDecodeError, ValueError):
        return TerminalEnvironment(
            launcher=launcher,
            settings_error="Terminal 设置无法严格解析",
        )
    return TerminalEnvironment(
        launcher=launcher,
        profiles=parse_terminal_profiles(settings),
        default_profile_guid=_normalize_guid(settings.get("defaultProfile")),
        persistence_enabled=(
            settings.get("firstWindowPreference") == "persistedWindowLayout"
        ),
    )


def _normalize_guid(value: object) -> Optional[str]:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        return "{" + str(UUID(value.strip().strip("{}"))) + "}"
    except ValueError:
        return None


def parse_terminal_profiles(settings: object) -> Dict[str, str]:
    if not isinstance(settings, dict):
        return {}
    profiles = settings.get("profiles", {})
    items = profiles.get("list", []) if isinstance(profiles, dict) else []
    result: Dict[str, str] = {}
    for item in items if isinstance(items, list) else []:
        if not isinstance(item, dict):
            continue
        guid = _normalize_guid(item.get("guid"))
        name = item.get("name")
        if guid and isinstance(name, str):
            result[guid.casefold()] = name
    return result


def _workspace_layout(layout: object, state: Dict[str, object]) -> object:
    if not isinstance(layout, dict):
        return layout
    actions = layout.get("tabLayout")
    if not isinstance(actions, list) or len(actions) != 1:
        return layout
    action = actions[0]
    if not isinstance(action, dict) or action.get("action") != "openWorkspace":
        return layout
    name = action.get("name")
    workspaces = state.get("persistedWorkspaces", {})
    if isinstance(name, str) and isinstance(workspaces, dict):
        return workspaces.get(name, layout)
    return layout


def _integer_pair(value: object) -> Optional[Tuple[int, int]]:
    if isinstance(value, str):
        parts = [part.strip() for part in value.split(",")]
    elif isinstance(value, (list, tuple)):
        parts = list(value)
    elif isinstance(value, dict):
        parts = [value.get("x", value.get("width")), value.get("y", value.get("height"))]
    else:
        return None
    if len(parts) != 2:
        return None
    try:
        return int(parts[0]), int(parts[1])
    except (TypeError, ValueError):
        return None


def _parse_window(layout: object, profiles: Dict[str, str]) -> Optional[TerminalWindowState]:
    if not isinstance(layout, dict):
        return None
    actions = layout.get("tabLayout", [])
    if not isinstance(actions, list):
        return None
    tabs: List[TerminalTabSnapshot] = []
    active_index: Optional[int] = None
    window_name = ""
    current_tab: Optional[TerminalTabSnapshot] = None
    for action in actions:
        if not isinstance(action, dict):
            continue
        action_name = action.get("action")
        if action_name == "newTab":
            guid = _normalize_guid(action.get("profile"))
            profile_name = profiles.get(guid.casefold(), "") if guid else ""
            directory = action.get("startingDirectory")
            title = action.get("tabTitle")
            current_tab = TerminalTabSnapshot(
                profile_guid=guid,
                profile_name=profile_name,
                starting_directory=directory if isinstance(directory, str) else None,
                title=title if isinstance(title, str) else "",
                index=len(tabs),
            )
            tabs.append(current_tab)
        elif action_name == "renameTab" and current_tab is not None:
            title = action.get("title")
            if isinstance(title, str):
                current_tab.title = title
        elif action_name == "switchToTab":
            index = action.get("index")
            if isinstance(index, int):
                active_index = index
        elif action_name == "renameWindow":
            name = action.get("name")
            if isinstance(name, str):
                window_name = name
    if not tabs:
        return None
    selected = active_index if active_index is not None else len(tabs) - 1
    if not 0 <= selected < len(tabs):
        selected = len(tabs) - 1
    tabs[selected].active = True
    return TerminalWindowState(
        window_name=window_name,
        tabs=tabs,
        initial_position=_integer_pair(layout.get("initialPosition")),
        initial_size=_integer_pair(layout.get("initialSize")),
    )


def parse_terminal_state(state: object, profiles: Dict[str, str]) -> TerminalStateSnapshot:
    snapshot = TerminalStateSnapshot(profiles=profiles)
    if not isinstance(state, dict):
        snapshot.warnings.append("Terminal 状态格式无法识别")
        return snapshot
    layouts = state.get("persistedWindowLayouts", [])
    if not isinstance(layouts, list):
        snapshot.warnings.append("Terminal 状态格式无法识别")
        return snapshot
    for raw_layout in layouts:
        window = _parse_window(_workspace_layout(raw_layout, state), profiles)
        if window:
            snapshot.windows.append(window)
    return snapshot


def load_terminal_snapshot(
    settings_path: Path,
    state_path: Path,
    now_timestamp: Optional[float] = None,
) -> TerminalStateSnapshot:
    try:
        settings = json.loads(Path(settings_path).read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return TerminalStateSnapshot(warnings=["Terminal 设置无法解析"])
    profiles = parse_terminal_profiles(settings)
    try:
        state = json.loads(Path(state_path).read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return TerminalStateSnapshot(
            profiles=profiles,
            warnings=["Terminal 状态无法解析，将按普通窗口保存"],
        )
    snapshot = parse_terminal_state(state, profiles)
    now = time.time() if now_timestamp is None else now_timestamp
    try:
        age = now - Path(state_path).stat().st_mtime
    except OSError:
        age = 0
    if age > STATE_STALE_SECONDS:
        snapshot.warnings.append("Terminal 状态超过 6 分钟未更新")
    return snapshot


def match_terminal_windows(
    live_windows: Sequence[LiveWindow],
    snapshot: TerminalStateSnapshot,
    monitors: Optional[Sequence[MonitorSnapshot]] = None,
) -> Dict[int, TerminalWindowState]:
    """Bind persisted layouts to HWNDs only when a global match is unambiguous.

    Terminal 持久化布局中的 initialPosition/initialSize 可能是物理像素或 DIP;
    提供 monitors 时两种解释都在容差内接受,避免高分屏下几何匹配失败。
    """
    if snapshot.warnings:
        return {}
    unmatched_live = list(live_windows)
    unmatched_state = list(snapshot.windows)
    matches: Dict[int, TerminalWindowState] = {}
    dpis: Dict[int, int] = {}
    if monitors:
        for live in unmatched_live:
            try:
                monitor = monitor_for_window(live.hwnd, monitors)
            except (pywintypes.error, OSError, ValueError, TypeError):
                continue
            if monitor:
                dpis[live.hwnd] = monitor.dpi

    def near(actual: int, expected: int, hwnd: int) -> bool:
        if abs(actual - expected) <= 40:
            return True
        dpi = dpis.get(hwnd)
        if dpi:
            scale = dpi / 96.0
            return abs(actual - round(expected * scale)) <= 40
        return False

    def bind(live: LiveWindow, state: TerminalWindowState) -> None:
        matches[live.hwnd] = state
        unmatched_live.remove(live)
        unmatched_state.remove(state)

    for state in list(unmatched_state):
        if not state.window_name:
            continue
        candidates = [
            live for live in unmatched_live
            if state.window_name.casefold() in live.title.casefold()
        ]
        if len(candidates) == 1:
            bind(candidates[0], state)

    for state in list(unmatched_state):
        if state.initial_position is None:
            continue
        left, top = state.initial_position
        candidates = [
            live for live in unmatched_live
            if near(live.rect.left, left, live.hwnd)
            and near(live.rect.top, top, live.hwnd)
        ]
        if len(candidates) > 1 and state.initial_size is not None:
            width, height = state.initial_size
            candidates = [
                live for live in candidates
                if near(live.rect.width, width, live.hwnd)
                and near(live.rect.height, height, live.hwnd)
            ]
        if len(candidates) == 1:
            bind(candidates[0], state)

    if len(unmatched_live) == 1 and len(unmatched_state) == 1:
        matches[unmatched_live[0].hwnd] = unmatched_state[0]
    return matches


def _atomic_write(path: Path, text: str) -> None:
    temporary = path.with_name(path.name + ".deskpack.tmp")
    temporary.write_text(text, encoding="utf-8")
    os.replace(temporary, path)


def enable_terminal_persistence(settings_path: Path) -> Path:
    settings_path = Path(settings_path)
    try:
        original = settings_path.read_text(encoding="utf-8-sig")
        settings = json.loads(original)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise TerminalIntegrationError(
            "Terminal 设置包含注释或格式特殊，请人工添加 firstWindowPreference"
        ) from exc
    if not isinstance(settings, dict):
        raise TerminalIntegrationError("Terminal 设置不是 JSON 对象，需要人工处理")
    backup = settings_path.with_name(settings_path.name + ".deskpack.bak")
    if not backup.exists():
        backup.write_text(original, encoding="utf-8")
    if settings.get("firstWindowPreference") != "persistedWindowLayout":
        settings["firstWindowPreference"] = "persistedWindowLayout"
        _atomic_write(settings_path, json.dumps(settings, ensure_ascii=False, indent=4) + "\n")
    return backup


def restore_terminal_persistence(
    settings_path: Path,
    original_value: Optional[str],
) -> None:
    settings_path = Path(settings_path)
    try:
        settings = json.loads(settings_path.read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise TerminalIntegrationError(
            "Terminal 设置无法解析，不能自动撤销"
        ) from exc
    if not isinstance(settings, dict):
        raise TerminalIntegrationError("Terminal 设置不是 JSON 对象，不能自动撤销")
    if original_value is None:
        settings.pop("firstWindowPreference", None)
    else:
        settings["firstWindowPreference"] = original_value
    _atomic_write(
        settings_path,
        json.dumps(settings, ensure_ascii=False, indent=4) + "\n",
    )


POWERSHELL_INTEGRATION_BLOCK = r'''# DeskPack Terminal CWD BEGIN
# Reports the current directory to Windows Terminal using OSC 9;9.
if ($env:WT_SESSION -and -not $global:DeskPackPromptInstalled) {
    $global:DeskPackPromptInstalled = $true
    $script:DeskPackPreviousPrompt = $function:prompt
    function global:prompt {
        $loc = $executionContext.SessionState.Path.CurrentLocation
        if ($loc.Provider.Name -eq "FileSystem") {
            $Host.UI.Write("$([char]27)]9;9;`"$($loc.ProviderPath)`"$([char]27)\")
        }
        if ($script:DeskPackPreviousPrompt) {
            & $script:DeskPackPreviousPrompt
        } else {
            "PS $loc$('>' * ($nestedPromptLevel + 1)) "
        }
    }
}
# DeskPack Terminal CWD END'''


def install_powershell_integration(profile_path: Path) -> Path:
    profile_path = Path(profile_path)
    profile_path.parent.mkdir(parents=True, exist_ok=True)
    original = profile_path.read_text(encoding="utf-8") if profile_path.exists() else ""
    backup = profile_path.with_name(profile_path.name + ".deskpack.bak")
    if not backup.exists():
        backup.write_text(original, encoding="utf-8")
    if POWERSHELL_MARKER_BEGIN not in original:
        prefix = original.rstrip("\r\n")
        updated = (prefix + "\n\n" if prefix else "") + POWERSHELL_INTEGRATION_BLOCK + "\n"
        _atomic_write(profile_path, updated)
    return backup


def remove_powershell_integration(profile_path: Path) -> None:
    profile_path = Path(profile_path)
    try:
        text = profile_path.read_text(encoding="utf-8")
    except OSError:
        return
    start = text.find(POWERSHELL_MARKER_BEGIN)
    end = text.find(POWERSHELL_MARKER_END)
    if start < 0 or end < start:
        return
    end += len(POWERSHELL_MARKER_END)
    before = text[:start].rstrip("\r\n")
    after = text[end:].lstrip("\r\n")
    updated = (before + "\n" if before else "") + after
    _atomic_write(profile_path, updated)


def query_powershell_profiles(
    executables: Optional[Mapping[str, Path]] = None,
    run_command: Callable[..., object] = subprocess.run,
) -> Dict[str, Path]:
    if executables is None:
        candidates: Dict[str, Path] = {}
        windows_power_shell = Path(
            os.environ.get("SystemRoot", r"C:\Windows")
        ) / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"
        if windows_power_shell.is_file():
            candidates["Windows PowerShell"] = windows_power_shell
        pwsh = shutil.which("pwsh.exe") or shutil.which("pwsh")
        if pwsh:
            candidates["PowerShell 7"] = Path(pwsh)
        executables = candidates
    profiles: Dict[str, Path] = {}
    for label, executable in executables.items():
        try:
            completed = run_command(
                [
                    str(executable),
                    "-NoLogo",
                    "-NoProfile",
                    "-NonInteractive",
                    "-Command",
                    "$PROFILE.CurrentUserCurrentHost",
                ],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=10,
                check=False,
                shell=False,
            )
            if getattr(completed, "returncode", 1) == 0:
                value = str(getattr(completed, "stdout", "")).strip()
                if value:
                    profiles[label] = Path(value)
        except (OSError, subprocess.SubprocessError):
            continue
    return profiles


def _profile_for_tab(tab: TerminalTabSnapshot, profiles: Dict[str, str]) -> str:
    guid = _normalize_guid(tab.profile_guid)
    if guid and guid.casefold() in profiles:
        return guid
    by_name = {name.casefold(): key for key, name in profiles.items()}
    mapped = by_name.get(tab.profile_name.casefold())
    if mapped:
        return _normalize_guid(mapped) or mapped
    raise TerminalProfileMissing(tab.profile_name or tab.profile_guid or "unknown")


def _safe_starting_directory(value: Optional[str]) -> Optional[str]:
    if not value or "\x00" in value or not ntpath.isabs(value):
        return None
    return ntpath.normpath(value)


def build_terminal_commands(
    resource: WindowResource,
    package_id: str,
    available_profiles: Dict[str, str],
) -> Tuple[str, List[List[str]]]:
    package_key = re.sub(r"[^a-zA-Z0-9]", "", package_id)[:12] or "package"
    resource_key = re.sub(r"[^a-zA-Z0-9]", "", resource.resource_id)[:12]
    window_name = f"deskpack-{package_key}-{resource_key}"
    commands: List[List[str]] = []
    for tab in sorted(resource.terminal_tabs, key=lambda item: item.index):
        profile = _profile_for_tab(tab, available_profiles)
        command = ["-w", window_name, "new-tab", "-p", profile]
        directory = _safe_starting_directory(tab.starting_directory)
        if directory:
            command.extend(["-d", directory])
        commands.append(command)
    active = next((tab.index for tab in resource.terminal_tabs if tab.active), None)
    if active is not None and len(commands) > 1:
        commands.append(["-w", window_name, "focus-tab", "-t", str(active)])
    return window_name, commands


def focus_terminal_resource(
    resource: WindowResource,
    package_id: str,
    launcher: Path,
    run_process: Callable[..., object] = subprocess.Popen,
) -> None:
    package_key = re.sub(r"[^a-zA-Z0-9]", "", package_id)[:12] or "package"
    resource_key = re.sub(r"[^a-zA-Z0-9]", "", resource.resource_id)[:12]
    window_name = f"deskpack-{package_key}-{resource_key}"
    active = next((tab.index for tab in resource.terminal_tabs if tab.active), None)
    if active is None:
        return
    run_process(
        [str(launcher), "-w", window_name, "focus-tab", "-t", str(active)],
        shell=False,
        close_fds=True,
    )


def launch_terminal_resource(
    resource: WindowResource,
    package_id: str,
    launcher: Path,
    available_profiles: Dict[str, str],
    run_process: Callable[..., object] = subprocess.Popen,
) -> str:
    window_name, commands = build_terminal_commands(
        resource, package_id, available_profiles
    )
    for command in commands:
        run_process(
            [str(launcher), *command],
            shell=False,
            close_fds=True,
        )
    return window_name


def preflight_terminal_resources(
    resources: Sequence[WindowResource],
    environment: TerminalEnvironment,
) -> TerminalPreflight:
    missing_profiles: List[str] = []
    missing_directories: List[str] = []
    for resource in resources:
        if resource.kind != ResourceKind.TERMINAL or not resource.enabled:
            continue
        for tab in resource.terminal_tabs:
            try:
                _profile_for_tab(tab, environment.profiles)
            except TerminalProfileMissing:
                label = tab.profile_name or tab.profile_guid or "未知 Profile"
                if label not in missing_profiles:
                    missing_profiles.append(label)
            if tab.starting_directory and not Path(tab.starting_directory).is_dir():
                if tab.starting_directory not in missing_directories:
                    missing_directories.append(tab.starting_directory)
    return TerminalPreflight(
        launcher_missing=not environment.launcher,
        missing_profiles=missing_profiles,
        missing_directories=missing_directories,
    )
