from types import SimpleNamespace

from deskpack.models import OfficeApplication, ResourceKind
from deskpack.office_adapter import (
    collect_office_documents,
    find_open_office_hwnd,
    match_office_window,
)
from deskpack.platform_win import LiveWindow
from deskpack.models import Rect


class FakeGetActiveObject:
    def __init__(self, applications):
        self.applications = applications

    def __call__(self, prog_id):
        if prog_id not in self.applications:
            raise RuntimeError("not running")
        return self.applications[prog_id]


def document(name, full_name, saved, hwnd):
    return SimpleNamespace(
        Name=name,
        FullName=full_name,
        Saved=saved,
        Windows=[SimpleNamespace(HWND=hwnd)],
    )


def live_window(hwnd, executable, title):
    return LiveWindow(
        hwnd=hwnd,
        title=title,
        class_name="OfficeWindow",
        executable=executable,
        argv=[],
        working_directory=None,
        rect=Rect(left=0, top=0, right=800, bottom=600),
        show_state="normal",
        z_order=0,
    )


def test_collects_word_excel_and_powerpoint_by_hwnd() -> None:
    getter = FakeGetActiveObject({
        "Word.Application": SimpleNamespace(Documents=[document("notes.docx", r"E:\\notes.docx", True, 101)]),
        "Excel.Application": SimpleNamespace(Workbooks=[document("data.xlsx", r"E:\\data.xlsx", True, 102)]),
        "PowerPoint.Application": SimpleNamespace(Presentations=[document("talk.pptx", r"E:\\talk.pptx", False, 103)]),
    })

    snapshot = collect_office_documents(getter)

    assert snapshot.by_hwnd[101].application == OfficeApplication.WORD
    assert snapshot.by_hwnd[102].application == OfficeApplication.EXCEL
    assert snapshot.by_hwnd[103].application == OfficeApplication.POWERPOINT
    assert snapshot.by_hwnd[103].unsaved is True


def test_unsaved_document_without_absolute_path_has_no_file_reference() -> None:
    getter = FakeGetActiveObject({
        "PowerPoint.Application": SimpleNamespace(
            Presentations=[document("Presentation1", "Presentation1", False, 201)]
        ),
    })
    snapshot = collect_office_documents(getter)

    result = match_office_window(
        live_window(201, r"C:\\Office\\POWERPNT.EXE", "Presentation1 - PowerPoint"),
        snapshot,
    )

    assert result["kind"] == ResourceKind.OFFICE
    assert result["office_app"] == OfficeApplication.POWERPOINT
    assert result["uri"] is None
    assert result["file"] is None
    assert result["unsaved"] is True


def test_title_fallback_matches_saved_document_when_hwnd_is_unavailable() -> None:
    getter = FakeGetActiveObject({
        "Word.Application": SimpleNamespace(
            Documents=[document("chapter.docx", r"E:\\Thesis\\chapter.docx", True, 999)]
        ),
    })
    snapshot = collect_office_documents(getter)

    result = match_office_window(
        live_window(301, r"C:\\Office\\WINWORD.EXE", "chapter.docx - Word"),
        snapshot,
    )

    assert result["uri"] == r"E:\\Thesis\\chapter.docx"
    assert result["file"].original_path == r"E:\\Thesis\\chapter.docx"


def test_finds_open_office_document_by_normalized_path() -> None:
    getter = FakeGetActiveObject({
        "Excel.Application": SimpleNamespace(
            Workbooks=[document("DATA.xlsx", r"E:\\Study\\DATA.xlsx", True, 401)]
        ),
    })
    snapshot = collect_office_documents(getter)

    assert find_open_office_hwnd(
        snapshot,
        OfficeApplication.EXCEL,
        r"e:\\study\\data.xlsx",
    ) == 401
