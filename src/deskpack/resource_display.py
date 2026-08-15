from __future__ import annotations

from .models import OfficeApplication, ResourceKind, WindowResource


OFFICE_LABELS = {
    OfficeApplication.WORD: "Word",
    OfficeApplication.EXCEL: "Excel",
    OfficeApplication.POWERPOINT: "PowerPoint",
}


def resource_type_label(resource: WindowResource) -> str:
    if resource.kind == ResourceKind.OFFICE and resource.office_app:
        return OFFICE_LABELS.get(resource.office_app, "Office")
    labels = {
        ResourceKind.GENERIC: "应用",
        ResourceKind.EXPLORER: "文件夹",
        ResourceKind.OFFICE: "Office",
        ResourceKind.VSCODE: "VS Code",
        ResourceKind.TERMINAL: "Windows Terminal",
    }
    return labels.get(resource.kind, resource.kind.value)


def resource_display_text(resource: WindowResource) -> str:
    title = resource.resource_uri or resource.title
    if resource.kind == ResourceKind.TERMINAL:
        directory_count = sum(
            1 for tab in resource.terminal_tabs if tab.starting_directory
        )
        title += f" ({len(resource.terminal_tabs)} 个标签，{directory_count} 个目录)"
    if resource.unsaved:
        title += " [未保存]"
    if resource.capture_warnings:
        title += " [" + "；".join(resource.capture_warnings) + "]"
    return title
