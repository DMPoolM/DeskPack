from deskpack.models import (
    OfficeApplication,
    Rect,
    ResourceKind,
    TerminalTabSnapshot,
    WindowResource,
)
from deskpack.resource_display import resource_display_text, resource_type_label


def resource(**values) -> WindowResource:
    defaults = {
        "title": "窗口",
        "class_name": "test",
        "executable": r"C:\test.exe",
        "rect": Rect(left=0, top=0, right=800, bottom=600),
    }
    defaults.update(values)
    return WindowResource(**defaults)


def test_office_preview_uses_specific_application_name() -> None:
    assert resource_type_label(
        resource(kind=ResourceKind.OFFICE, office_app=OfficeApplication.WORD)
    ) == "Word"
    assert resource_type_label(
        resource(kind=ResourceKind.OFFICE, office_app=OfficeApplication.EXCEL)
    ) == "Excel"
    assert resource_type_label(
        resource(kind=ResourceKind.OFFICE, office_app=OfficeApplication.POWERPOINT)
    ) == "PowerPoint"


def test_terminal_preview_reports_tabs_directories_and_warnings() -> None:
    item = resource(
        kind=ResourceKind.TERMINAL,
        title="研究",
        terminal_tabs=[
            TerminalTabSnapshot(profile_name="PowerShell", starting_directory=r"E:\Study", index=0),
            TerminalTabSnapshot(profile_name="Ubuntu", index=1),
        ],
        capture_warnings=["状态可能过期"],
    )

    assert resource_type_label(item) == "Windows Terminal"
    assert resource_display_text(item) == "研究 (2 个标签，1 个目录) [状态可能过期]"
