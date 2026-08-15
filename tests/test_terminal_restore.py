from pathlib import Path

from deskpack.models import (
    CaptureScope,
    DesktopSnapshot,
    Rect,
    ResourceKind,
    TerminalTabSnapshot,
    WindowResource,
    WorkspaceManifest,
    WorkspaceRevision,
)
from deskpack.package_io import PackageContents
from deskpack.platform_win import LiveWindow
from deskpack.restore import close_captured_resources, restore_workspace
from deskpack.terminal_adapter import TerminalEnvironment, TerminalStateSnapshot, TerminalWindowState


GUID = "{61c54bbd-c2c6-5271-96e7-009a87ff44bf}"


class FakeVirtualDesktopService:
    moved = []

    def resolve(self, guid, ordinal):
        return DesktopSnapshot(guid=guid or "desktop", name="学习", ordinal=ordinal)

    def current(self):
        return DesktopSnapshot(guid="current", name="当前", ordinal=1)

    def move_window(self, hwnd, desktop):
        self.moved.append((hwnd, desktop.guid))


def test_restore_terminal_launches_safely_then_moves_and_places_hwnd(monkeypatch, tmp_path: Path) -> None:
    launched = {"value": False}
    calls = []
    placed = []
    terminal = WindowResource(
        kind=ResourceKind.TERMINAL,
        title="unsafe -Command calc.exe",
        class_name="CASCADIA_HOSTING_WINDOW_CLASS",
        executable="cmd.exe",
        argv=["/c", "calc.exe"],
        desktop_guid="desktop-2",
        desktop_ordinal=2,
        rect=Rect(left=10, top=20, right=810, bottom=620),
        terminal_tabs=[
            TerminalTabSnapshot(
                profile_guid=GUID,
                profile_name="Windows PowerShell",
                index=0,
                active=True,
            )
        ],
    )
    revision = WorkspaceRevision(
        revision_id="terminal",
        scope=CaptureScope.CURRENT_DESKTOP,
        windows=[terminal],
    )
    manifest = WorkspaceManifest(
        package_id="package-id",
        name="Terminal",
        current_revision="terminal",
        revision_ids=["terminal"],
    )
    package = PackageContents(tmp_path / "terminal.wspack", manifest, revision, "")
    live = LiveWindow(
        hwnd=303,
        title="Windows PowerShell",
        class_name="CASCADIA_HOSTING_WINDOW_CLASS",
        executable=r"C:\Program Files\WindowsApps\WindowsTerminal.exe",
        argv=[],
        working_directory=None,
        rect=terminal.rect,
        show_state="normal",
        z_order=0,
    )

    monkeypatch.setattr("deskpack.restore.VirtualDesktopService", FakeVirtualDesktopService)
    monkeypatch.setattr("deskpack.restore.enumerate_monitors", lambda: [])
    monkeypatch.setattr("deskpack.restore.collect_office_documents", lambda: object())
    monkeypatch.setattr(
        "deskpack.restore.enumerate_windows",
        lambda: [live] if launched["value"] else [],
    )
    monkeypatch.setattr(
        "deskpack.restore.inspect_terminal_environment",
        lambda: TerminalEnvironment(
            launcher=str(tmp_path / "wt.exe"),
            profiles={GUID.casefold(): "Windows PowerShell"},
            default_profile_guid=GUID,
        ),
    )
    monkeypatch.setattr(
        "deskpack.restore.load_current_terminal_snapshot",
        lambda: TerminalStateSnapshot(),
    )

    def launch(resource, package_id, launcher, profiles):
        calls.append((resource, package_id, launcher, profiles))
        launched["value"] = True
        return "deskpack-window"

    monkeypatch.setattr("deskpack.restore.launch_terminal_resource", launch)
    monkeypatch.setattr("deskpack.restore.place_window", lambda hwnd, rect, state: placed.append((hwnd, rect)))
    monkeypatch.setattr("deskpack.restore.time.sleep", lambda _: None)

    report = restore_workspace(package)

    assert calls[0][1] == "package-id"
    assert calls[0][2] == Path(tmp_path / "wt.exe")
    assert report.items[0].status == "opened"
    assert FakeVirtualDesktopService.moved[-1] == (303, "desktop-2")
    assert placed[-1] == (303, terminal.rect)


def test_terminal_close_requires_explicit_permission_and_reports_request(monkeypatch) -> None:
    terminal = WindowResource(
        kind=ResourceKind.TERMINAL,
        title="Terminal",
        class_name="CASCADIA_HOSTING_WINDOW_CLASS",
        executable=r"C:\WindowsTerminal.exe",
        rect=Rect(left=0, top=0, right=800, bottom=600),
        metadata={"hwnd": 303},
    )
    revision = WorkspaceRevision(
        scope=CaptureScope.CURRENT_DESKTOP,
        windows=[terminal],
    )
    live = LiveWindow(
        hwnd=303,
        title="Terminal",
        class_name="CASCADIA_HOSTING_WINDOW_CLASS",
        executable=r"C:\WindowsTerminal.exe",
        argv=[],
        working_directory=None,
        rect=terminal.rect,
        show_state="normal",
        z_order=0,
    )
    closed = []
    monkeypatch.setattr("deskpack.restore.enumerate_windows", lambda: [live])
    monkeypatch.setattr("deskpack.restore.collect_office_documents", lambda: object())
    monkeypatch.setattr("deskpack.restore.close_window", lambda hwnd: closed.append(hwnd))

    kept = close_captured_resources(revision)
    requested = close_captured_resources(revision, close_terminals=True)

    assert kept.items[0].status == "skipped"
    assert closed == [303]
    assert requested.items[0].status == "close_requested"


def test_restore_does_not_duplicate_unlocatable_named_terminal(monkeypatch, tmp_path: Path) -> None:
    terminal = WindowResource(
        resource_id="resource-id",
        kind=ResourceKind.TERMINAL,
        title="Terminal",
        class_name="CASCADIA_HOSTING_WINDOW_CLASS",
        executable="ignored.exe",
        rect=Rect(left=0, top=0, right=800, bottom=600),
        terminal_tabs=[TerminalTabSnapshot(profile_guid=GUID, index=0, active=True)],
    )
    revision = WorkspaceRevision(
        revision_id="terminal",
        scope=CaptureScope.CURRENT_DESKTOP,
        windows=[terminal],
    )
    manifest = WorkspaceManifest(
        package_id="package-id",
        name="Terminal",
        current_revision="terminal",
        revision_ids=["terminal"],
    )
    package = PackageContents(tmp_path / "terminal.wspack", manifest, revision, "")
    monkeypatch.setattr("deskpack.restore.VirtualDesktopService", FakeVirtualDesktopService)
    monkeypatch.setattr("deskpack.restore.enumerate_monitors", lambda: [])
    monkeypatch.setattr("deskpack.restore.enumerate_windows", lambda: [])
    monkeypatch.setattr("deskpack.restore.collect_office_documents", lambda: object())
    monkeypatch.setattr(
        "deskpack.restore.inspect_terminal_environment",
        lambda: TerminalEnvironment(
            launcher=str(tmp_path / "wt.exe"),
            profiles={GUID.casefold(): "Windows PowerShell"},
        ),
    )
    monkeypatch.setattr(
        "deskpack.restore.load_current_terminal_snapshot",
        lambda: TerminalStateSnapshot(
            windows=[TerminalWindowState(
                window_name="deskpack-packageid-resourceid",
                tabs=[TerminalTabSnapshot(profile_guid=GUID, index=0)],
            )],
            warnings=["Terminal 状态超过 6 分钟未更新"],
        ),
    )
    launched = []
    monkeypatch.setattr("deskpack.restore.launch_terminal_resource", lambda *args: launched.append(args))

    report = restore_workspace(package)

    assert launched == []
    assert report.items[0].status == "failed"
    assert "重复" in report.items[0].detail
