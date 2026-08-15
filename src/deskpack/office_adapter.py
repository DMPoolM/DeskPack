from __future__ import annotations

import ntpath
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional

import pythoncom
import win32com.client

from .models import FileReference, OfficeApplication, ResourceKind
from .platform_win import LiveWindow


OFFICE_EXECUTABLES = {
    "winword.exe": OfficeApplication.WORD,
    "excel.exe": OfficeApplication.EXCEL,
    "powerpnt.exe": OfficeApplication.POWERPOINT,
}


@dataclass
class OfficeDocument:
    application: OfficeApplication
    name: str
    path: Optional[str]
    unsaved: bool
    hwnds: List[int] = field(default_factory=list)


@dataclass
class OfficeSnapshot:
    documents: List[OfficeDocument] = field(default_factory=list)
    by_hwnd: Dict[int, OfficeDocument] = field(default_factory=dict)


def _window_handles(document: object) -> List[int]:
    handles: List[int] = []
    try:
        windows = document.Windows
    except Exception:
        return handles
    for window in windows:
        for attribute in ("HWND", "Hwnd", "hwnd"):
            try:
                handle = int(getattr(window, attribute))
            except (AttributeError, TypeError, ValueError):
                continue
            if handle:
                handles.append(handle)
                break
    return handles


def _add_documents(
    snapshot: OfficeSnapshot,
    application: OfficeApplication,
    documents: object,
) -> None:
    for document in documents:
        try:
            name = str(document.Name)
            full_name = str(document.FullName)
            unsaved = not bool(document.Saved)
        except Exception:
            continue
        path = full_name if ntpath.isabs(full_name) else None
        item = OfficeDocument(
            application=application,
            name=name,
            path=path,
            unsaved=unsaved,
            hwnds=_window_handles(document),
        )
        snapshot.documents.append(item)
        for hwnd in item.hwnds:
            snapshot.by_hwnd[hwnd] = item


def collect_office_documents(
    get_active_object: Optional[Callable[[str], object]] = None,
) -> OfficeSnapshot:
    snapshot = OfficeSnapshot()
    getter = get_active_object or win32com.client.GetActiveObject
    pythoncom.CoInitialize()
    definitions = (
        ("Word.Application", OfficeApplication.WORD, "Documents"),
        ("Excel.Application", OfficeApplication.EXCEL, "Workbooks"),
        ("PowerPoint.Application", OfficeApplication.POWERPOINT, "Presentations"),
    )
    for prog_id, application, collection_name in definitions:
        try:
            office = getter(prog_id)
            _add_documents(snapshot, application, getattr(office, collection_name))
        except Exception:
            continue
    return snapshot


def match_office_window(window: LiveWindow, snapshot: OfficeSnapshot) -> Optional[Dict[str, object]]:
    executable_name = ntpath.basename(window.executable).lower()
    application = OFFICE_EXECUTABLES.get(executable_name)
    if application is None:
        return None
    document = snapshot.by_hwnd.get(window.hwnd)
    if document is None or document.application != application:
        title = window.title.casefold()
        document = next(
            (
                item
                for item in snapshot.documents
                if item.application == application and item.name.casefold() in title
            ),
            None,
        )
    if document is None:
        return {
            "kind": ResourceKind.OFFICE,
            "office_app": application,
            "unsaved": False,
        }
    reference = FileReference(original_path=document.path) if document.path else None
    return {
        "kind": ResourceKind.OFFICE,
        "office_app": document.application,
        "uri": document.path,
        "file": reference,
        "unsaved": document.unsaved,
    }


def open_office_paths(snapshot: OfficeSnapshot, application: OfficeApplication) -> List[str]:
    return [
        item.path.casefold()
        for item in snapshot.documents
        if item.application == application and item.path
    ]


def find_open_office_hwnd(
    snapshot: OfficeSnapshot,
    application: OfficeApplication,
    path: str,
) -> Optional[int]:
    target = ntpath.normcase(ntpath.normpath(path))
    for item in snapshot.documents:
        if item.application != application or not item.path:
            continue
        if ntpath.normcase(ntpath.normpath(item.path)) == target and item.hwnds:
            return item.hwnds[0]
    return None
