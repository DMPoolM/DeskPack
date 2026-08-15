import json
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from deskpack.models import Rect, ResourceKind, TerminalTabSnapshot, WindowResource
from deskpack.platform_win import LiveWindow
from deskpack.terminal_adapter import (
    TerminalEnvironment,
    TerminalIntegrationError,
    TerminalStateSnapshot,
    TerminalWindowState,
    build_terminal_commands,
    enable_terminal_persistence,
    focus_terminal_resource,
    install_powershell_integration,
    inspect_terminal_environment,
    launch_terminal_resource,
    load_terminal_snapshot,
    match_terminal_windows,
    parse_terminal_profiles,
    parse_terminal_state,
    remove_powershell_integration,
    restore_terminal_persistence,
    preflight_terminal_resources,
    query_powershell_profiles,
)


POWERSHELL_GUID = "{61c54bbd-c2c6-5271-96e7-009a87ff44bf}"
PWSH_GUID = "{574e775e-4f2a-5b96-ac1e-a2962a402336}"


def settings_payload():
    return {
        "defaultProfile": POWERSHELL_GUID,
        "profiles": {
            "list": [
                {"guid": POWERSHELL_GUID, "name": "Windows PowerShell"},
                {"guid": PWSH_GUID, "name": "PowerShell"},
            ]
        },
    }


def test_parses_tabs_active_index_and_named_workspace_without_commands() -> None:
    malicious = "pwsh.exe -Command Remove-Item C:\\\\Data"
    state = {
        "persistedWindowLayouts": [
            {"tabLayout": [{"action": "openWorkspace", "name": "research"}]}
        ],
        "persistedWorkspaces": {
            "research": {
                "tabLayout": [
                    {
                        "action": "newTab",
                        "profile": POWERSHELL_GUID,
                        "startingDirectory": r"E:\\Study",
                        "tabTitle": "Study",
                        "commandline": malicious,
                    },
                    {
                        "action": "newTab",
                        "profile": PWSH_GUID,
                        "startingDirectory": r"E:\\Code",
                    },
                    {"action": "switchToTab", "index": 0},
                    {"action": "renameWindow", "name": "research"},
                ]
            }
        },
    }

    snapshot = parse_terminal_state(state, parse_terminal_profiles(settings_payload()))

    assert len(snapshot.windows) == 1
    assert snapshot.windows[0].window_name == "research"
    assert [tab.profile_name for tab in snapshot.windows[0].tabs] == [
        "Windows PowerShell",
        "PowerShell",
    ]
    assert snapshot.windows[0].tabs[0].active is True
    assert malicious not in snapshot.model_dump_json()


def test_load_terminal_snapshot_marks_state_older_than_six_minutes(tmp_path: Path) -> None:
    settings = tmp_path / "settings.json"
    state = tmp_path / "state.json"
    settings.write_text(json.dumps(settings_payload()), encoding="utf-8")
    state.write_text(json.dumps({"persistedWindowLayouts": []}), encoding="utf-8")
    os.utime(state, (1000, 1000))

    snapshot = load_terminal_snapshot(settings, state, now_timestamp=1361)

    assert "Terminal 状态超过 6 分钟未更新" in snapshot.warnings


def test_enable_terminal_persistence_is_atomic_backed_up_and_idempotent(tmp_path: Path) -> None:
    settings = tmp_path / "settings.json"
    original = json.dumps(settings_payload(), ensure_ascii=False, indent=2)
    settings.write_text(original, encoding="utf-8")

    backup = enable_terminal_persistence(settings)
    second_backup = enable_terminal_persistence(settings)

    assert backup == second_backup
    assert backup.read_text(encoding="utf-8") == original
    assert json.loads(settings.read_text(encoding="utf-8"))["firstWindowPreference"] == "persistedWindowLayout"


def test_commented_terminal_settings_require_manual_edit(tmp_path: Path) -> None:
    settings = tmp_path / "settings.json"
    settings.write_text('{\n  // keep my comment\n  "profiles": {"list": []}\n}', encoding="utf-8")

    with pytest.raises(TerminalIntegrationError, match="人工"):
        enable_terminal_persistence(settings)

    assert not settings.with_name("settings.json.deskpack.bak").exists()


def test_powershell_prompt_block_is_idempotent_and_removable(tmp_path: Path) -> None:
    profile = tmp_path / "profile.ps1"
    profile.write_text('function prompt { "custom> " }\n', encoding="utf-8")

    install_powershell_integration(profile)
    install_powershell_integration(profile)
    installed = profile.read_text(encoding="utf-8")

    assert installed.count("# DeskPack Terminal CWD BEGIN") == 1
    assert "OSC 9;9" in installed
    remove_powershell_integration(profile)
    assert profile.read_text(encoding="utf-8") == 'function prompt { "custom> " }\n'


def test_terminal_restore_commands_never_include_saved_shell_commands() -> None:
    resource = WindowResource(
        kind=ResourceKind.TERMINAL,
        title="pwsh.exe -Command calc.exe",
        class_name="CASCADIA_HOSTING_WINDOW_CLASS",
        executable=r"C:\\Program Files\\WindowsApps\\WindowsTerminal.exe",
        rect=Rect(left=0, top=0, right=1000, bottom=700),
        terminal_tabs=[
            TerminalTabSnapshot(
                profile_guid=POWERSHELL_GUID,
                profile_name="Windows PowerShell",
                starting_directory=r"E:\\Study",
                title="pwsh.exe -Command calc.exe",
                index=0,
                active=True,
            )
        ],
    )

    window_name, commands = build_terminal_commands(
        resource,
        "package-id",
        {POWERSHELL_GUID.casefold(): "Windows PowerShell"},
    )
    flattened = " ".join(part for command in commands for part in command)

    assert window_name.startswith("deskpack-")
    assert commands[0][-2:] == ["-d", r"E:\Study"]
    assert "-Command" not in flattened
    assert "calc.exe" not in flattened


def terminal_window(hwnd: int, title: str, rect: Rect, z_order: int) -> LiveWindow:
    return LiveWindow(
        hwnd=hwnd,
        title=title,
        class_name="CASCADIA_HOSTING_WINDOW_CLASS",
        executable=r"C:\Program Files\WindowsApps\WindowsTerminal.exe",
        argv=[],
        working_directory=None,
        rect=rect,
        show_state="normal",
        z_order=z_order,
    )


def test_matches_all_terminal_windows_globally_by_persisted_geometry() -> None:
    state = {
        "persistedWindowLayouts": [
            {
                "initialPosition": "20, 30",
                "initialSize": "900, 600",
                "tabLayout": [{"action": "newTab", "profile": POWERSHELL_GUID}],
            },
            {
                "initialPosition": "1200, 80",
                "initialSize": "800, 500",
                "tabLayout": [{"action": "newTab", "profile": PWSH_GUID}],
            },
        ]
    }
    snapshot = parse_terminal_state(state, parse_terminal_profiles(settings_payload()))
    live = [
        terminal_window(202, "PowerShell", Rect(left=1202, top=82, right=2002, bottom=582), 0),
        terminal_window(101, "Windows PowerShell", Rect(left=22, top=32, right=922, bottom=632), 1),
    ]

    matches = match_terminal_windows(live, snapshot)

    assert matches[101].tabs[0].profile_name == "Windows PowerShell"
    assert matches[202].tabs[0].profile_name == "PowerShell"


def test_does_not_guess_terminal_match_when_state_is_ambiguous() -> None:
    snapshot = parse_terminal_state(
        {
            "persistedWindowLayouts": [
                {"tabLayout": [{"action": "newTab", "profile": POWERSHELL_GUID}]}
            ]
        },
        parse_terminal_profiles(settings_payload()),
    )
    live = [
        terminal_window(101, "Terminal", Rect(left=0, top=0, right=800, bottom=600), 0),
        terminal_window(202, "Terminal", Rect(left=0, top=0, right=800, bottom=600), 1),
    ]

    assert match_terminal_windows(live, snapshot) == {}


def test_does_not_match_multiple_terminal_windows_by_order_alone() -> None:
    snapshot = parse_terminal_state(
        {
            "persistedWindowLayouts": [
                {"tabLayout": [{"action": "newTab", "profile": POWERSHELL_GUID}]},
                {"tabLayout": [{"action": "newTab", "profile": PWSH_GUID}]},
            ]
        },
        parse_terminal_profiles(settings_payload()),
    )
    live = [
        terminal_window(101, "Terminal", Rect(left=0, top=0, right=800, bottom=600), 0),
        terminal_window(202, "Terminal", Rect(left=900, top=0, right=1700, bottom=600), 1),
    ]

    assert match_terminal_windows(live, snapshot) == {}


def test_stale_terminal_state_never_matches_even_with_geometry() -> None:
    snapshot = TerminalStateSnapshot(
        windows=[
            TerminalWindowState(
                initial_position=(0, 0),
                initial_size=(800, 600),
                tabs=[TerminalTabSnapshot(profile_guid=POWERSHELL_GUID, index=0)],
            )
        ],
        warnings=["Terminal 状态超过 6 分钟未更新"],
    )
    live = [terminal_window(101, "Terminal", Rect(left=0, top=0, right=800, bottom=600), 0)]

    assert match_terminal_windows(live, snapshot) == {}


def test_matches_unique_position_when_persisted_size_uses_terminal_cells() -> None:
    snapshot = TerminalStateSnapshot(
        windows=[
            TerminalWindowState(
                initial_position=(20, 30),
                initial_size=(120, 30),
                tabs=[TerminalTabSnapshot(profile_guid=POWERSHELL_GUID, index=0)],
            ),
            TerminalWindowState(
                initial_position=(1200, 80),
                initial_size=(100, 25),
                tabs=[TerminalTabSnapshot(profile_guid=PWSH_GUID, index=0)],
            ),
        ]
    )
    live = [
        terminal_window(101, "Terminal", Rect(left=20, top=30, right=920, bottom=630), 0),
        terminal_window(202, "Terminal", Rect(left=1200, top=80, right=2000, bottom=580), 1),
    ]

    matches = match_terminal_windows(live, snapshot)

    assert matches[101].tabs[0].profile_guid == POWERSHELL_GUID
    assert matches[202].tabs[0].profile_guid == PWSH_GUID


def test_launch_terminal_uses_only_local_launcher_and_generated_arguments() -> None:
    calls = []
    item = WindowResource(
        kind=ResourceKind.TERMINAL,
        title="pwsh.exe -Command calc.exe",
        class_name="CASCADIA_HOSTING_WINDOW_CLASS",
        executable=r"cmd.exe",
        argv=["/c", "calc.exe"],
        rect=Rect(left=0, top=0, right=1000, bottom=700),
        terminal_tabs=[
            TerminalTabSnapshot(
                profile_guid=POWERSHELL_GUID,
                profile_name="Windows PowerShell",
                index=0,
                active=True,
            )
        ],
    )

    launch_terminal_resource(
        item,
        "package-id",
        Path(r"C:\Users\me\AppData\Local\Microsoft\WindowsApps\wt.exe"),
        {POWERSHELL_GUID.casefold(): "Windows PowerShell"},
        run_process=lambda argv, **kwargs: calls.append((argv, kwargs)),
    )

    flattened = " ".join(calls[0][0])
    assert calls[0][0][0].endswith("wt.exe")
    assert calls[0][1]["shell"] is False
    assert "cmd.exe" not in flattened
    assert "calc.exe" not in flattened
    assert "-Command" not in flattened


def test_terminal_preflight_lists_missing_launcher_profile_and_directory(tmp_path: Path) -> None:
    missing_directory = tmp_path / "missing"
    item = WindowResource(
        kind=ResourceKind.TERMINAL,
        title="Terminal",
        class_name="CASCADIA_HOSTING_WINDOW_CLASS",
        executable="ignored.exe",
        rect=Rect(left=0, top=0, right=1000, bottom=700),
        terminal_tabs=[
            TerminalTabSnapshot(
                profile_guid="{aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa}",
                profile_name="Missing",
                starting_directory=str(missing_directory),
                index=0,
            )
        ],
    )
    environment = TerminalEnvironment(
        launcher=None,
        profiles={POWERSHELL_GUID.casefold(): "Windows PowerShell"},
        default_profile_guid=POWERSHELL_GUID,
    )

    result = preflight_terminal_resources([item], environment)

    assert result.launcher_missing is True
    assert result.missing_profiles == ["Missing"]
    assert result.missing_directories == [str(missing_directory)]


def test_inspects_local_terminal_launcher_profiles_and_persistence(tmp_path: Path) -> None:
    settings = tmp_path / "settings.json"
    launcher = tmp_path / "wt.exe"
    launcher.write_bytes(b"")
    payload = settings_payload()
    payload["firstWindowPreference"] = "persistedWindowLayout"
    settings.write_text(json.dumps(payload), encoding="utf-8")

    environment = inspect_terminal_environment(settings, launcher)

    assert environment.launcher == str(launcher)
    assert environment.default_profile_guid == POWERSHELL_GUID
    assert environment.profiles[POWERSHELL_GUID.casefold()] == "Windows PowerShell"
    assert environment.persistence_enabled is True


def test_terminal_launcher_probe_tolerates_inaccessible_windowsapps_alias(
    tmp_path: Path,
    monkeypatch,
) -> None:
    settings = tmp_path / "settings.json"
    settings.write_text(json.dumps(settings_payload()), encoding="utf-8")
    launcher = tmp_path / "wt.exe"
    original_is_file = Path.is_file

    def inaccessible_alias(path):
        if path == launcher:
            raise OSError("WindowsApps alias is inaccessible")
        return original_is_file(path)

    monkeypatch.setattr(Path, "is_file", inaccessible_alias)
    monkeypatch.setattr("deskpack.terminal_adapter.shutil.which", lambda _: None)

    environment = inspect_terminal_environment(settings, launcher)

    assert environment.launcher is None
    assert environment.profiles[POWERSHELL_GUID.casefold()] == "Windows PowerShell"


def test_focus_existing_terminal_uses_only_fixed_focus_command() -> None:
    calls = []
    item = WindowResource(
        kind=ResourceKind.TERMINAL,
        title="-Command calc.exe",
        class_name="CASCADIA_HOSTING_WINDOW_CLASS",
        executable="cmd.exe",
        rect=Rect(left=0, top=0, right=1000, bottom=700),
        terminal_tabs=[
            TerminalTabSnapshot(profile_guid=POWERSHELL_GUID, index=0),
            TerminalTabSnapshot(profile_guid=PWSH_GUID, index=1, active=True),
        ],
    )

    focus_terminal_resource(
        item,
        "package-id",
        Path(r"C:\Windows\wt.exe"),
        run_process=lambda argv, **kwargs: calls.append((argv, kwargs)),
    )

    assert calls[0][0][-3:] == ["focus-tab", "-t", "1"]
    assert calls[0][1]["shell"] is False
    assert "calc.exe" not in " ".join(calls[0][0])


def test_terminal_persistence_undo_restores_only_original_setting(tmp_path: Path) -> None:
    settings = tmp_path / "settings.json"
    payload = settings_payload()
    payload["theme"] = "dark"
    settings.write_text(json.dumps(payload), encoding="utf-8")
    enable_terminal_persistence(settings)
    changed = json.loads(settings.read_text(encoding="utf-8"))
    changed["theme"] = "light"
    settings.write_text(json.dumps(changed), encoding="utf-8")

    restore_terminal_persistence(settings, original_value=None)

    restored = json.loads(settings.read_text(encoding="utf-8"))
    assert "firstWindowPreference" not in restored
    assert restored["theme"] == "light"


def test_queries_both_powershell_profile_paths_with_fixed_command(tmp_path: Path) -> None:
    calls = []

    def run(argv, **kwargs):
        calls.append((argv, kwargs))
        name = "windows.ps1" if "powershell.exe" in argv[0].casefold() else "pwsh.ps1"
        return SimpleNamespace(returncode=0, stdout=str(tmp_path / name) + "\n")

    profiles = query_powershell_profiles(
        {
            "Windows PowerShell": Path(r"C:\Windows\powershell.exe"),
            "PowerShell 7": Path(r"C:\Program Files\PowerShell\7\pwsh.exe"),
        },
        run_command=run,
    )

    assert set(profiles) == {"Windows PowerShell", "PowerShell 7"}
    assert all(call[1]["shell"] is False for call in calls)
    assert all(call[0][-1] == "$PROFILE.CurrentUserCurrentHost" for call in calls)
