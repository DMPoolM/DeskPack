from types import SimpleNamespace

from deskpack.capture import capture_workspace
from deskpack.models import (
    CaptureScope,
    DesktopSnapshot,
    MonitorSnapshot,
    Rect,
    ResourceKind,
    TerminalTabSnapshot,
)
from deskpack.platform_win import LiveWindow
from deskpack.terminal_adapter import TerminalStateSnapshot, TerminalWindowState


def live_terminal(hwnd: int, left: int, z_order: int) -> LiveWindow:
    return LiveWindow(
        hwnd=hwnd,
        title="Windows PowerShell",
        class_name="CASCADIA_HOSTING_WINDOW_CLASS",
        executable=r"C:\Program Files\WindowsApps\WindowsTerminal.exe",
        argv=[],
        working_directory=None,
        rect=Rect(left=left, top=0, right=left + 800, bottom=600),
        show_state="normal",
        z_order=z_order,
    )


class FakeVirtualDesktopService:
    def __init__(self) -> None:
        self.first = DesktopSnapshot(guid="desktop-1", name="一", ordinal=1)
        self.second = DesktopSnapshot(guid="desktop-2", name="二", ordinal=2)

    def desktops(self):
        return [self.first, self.second]

    def current(self):
        return self.second

    def desktop_for_window(self, hwnd):
        return self.first if hwnd == 101 else self.second


def test_terminal_state_is_matched_before_current_desktop_filter(monkeypatch) -> None:
    windows = [live_terminal(101, 0, 0), live_terminal(202, 1000, 1)]
    snapshot = TerminalStateSnapshot(
        windows=[
            TerminalWindowState(
                initial_position=(0, 0),
                initial_size=(800, 600),
                tabs=[TerminalTabSnapshot(profile_name="Windows PowerShell", index=0)],
            ),
            TerminalWindowState(
                initial_position=(1000, 0),
                initial_size=(800, 600),
                tabs=[TerminalTabSnapshot(profile_name="PowerShell", index=0)],
            ),
        ]
    )
    monitor = MonitorSnapshot(
        device_id="display",
        bounds=Rect(left=0, top=0, right=2000, bottom=1000),
        work_area=Rect(left=0, top=0, right=2000, bottom=960),
        primary=True,
    )
    monkeypatch.setattr("deskpack.capture.VirtualDesktopService", FakeVirtualDesktopService)
    monkeypatch.setattr("deskpack.capture.enumerate_windows", lambda: windows)
    monkeypatch.setattr("deskpack.capture.enumerate_monitors", lambda: [monitor])
    monkeypatch.setattr("deskpack.capture.monitor_for_window", lambda hwnd, monitors: monitor)
    monkeypatch.setattr("deskpack.capture.explorer_locations", lambda: {})
    monkeypatch.setattr("deskpack.capture.collect_office_documents", lambda: SimpleNamespace())
    monkeypatch.setattr("deskpack.capture.load_current_terminal_snapshot", lambda: snapshot)

    captured = capture_workspace(CaptureScope.CURRENT_DESKTOP)

    assert len(captured.windows) == 1
    assert captured.windows[0].kind == ResourceKind.TERMINAL
    assert captured.windows[0].terminal_tabs[0].profile_name == "PowerShell"


def test_unmatched_terminal_degrades_to_generic_with_warning(monkeypatch) -> None:
    window = live_terminal(202, 1000, 0)
    monitor = MonitorSnapshot(
        device_id="display",
        bounds=Rect(left=0, top=0, right=2000, bottom=1000),
        work_area=Rect(left=0, top=0, right=2000, bottom=960),
        primary=True,
    )
    monkeypatch.setattr("deskpack.capture.VirtualDesktopService", FakeVirtualDesktopService)
    monkeypatch.setattr("deskpack.capture.enumerate_windows", lambda: [window])
    monkeypatch.setattr("deskpack.capture.enumerate_monitors", lambda: [monitor])
    monkeypatch.setattr("deskpack.capture.monitor_for_window", lambda hwnd, monitors: monitor)
    monkeypatch.setattr("deskpack.capture.explorer_locations", lambda: {})
    monkeypatch.setattr("deskpack.capture.collect_office_documents", lambda: SimpleNamespace())
    monkeypatch.setattr(
        "deskpack.capture.load_current_terminal_snapshot",
        lambda: TerminalStateSnapshot(warnings=["Terminal 状态无法解析"]),
    )

    captured = capture_workspace(CaptureScope.CURRENT_DESKTOP)

    assert captured.windows[0].kind == ResourceKind.GENERIC
    assert "Terminal 状态无法解析" in captured.windows[0].capture_warnings
    assert any("普通窗口" in warning for warning in captured.windows[0].capture_warnings)
