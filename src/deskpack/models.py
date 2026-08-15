from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Any, Dict, List, Optional
from uuid import uuid4

from pydantic import BaseModel, Field, field_validator

from .constants import SCHEMA_VERSION


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


class CaptureScope(str, Enum):
    CURRENT_DESKTOP = "current_desktop"
    ALL_DESKTOPS = "all_desktops"


class ResourceKind(str, Enum):
    GENERIC = "generic"
    EXPLORER = "explorer"
    OFFICE = "office"
    VSCODE = "vscode"
    BROWSER = "browser"
    TERMINAL = "terminal"


class OfficeApplication(str, Enum):
    WORD = "word"
    EXCEL = "excel"
    POWERPOINT = "powerpoint"


class WorkspaceStatus(str, Enum):
    PAUSED = "paused"
    COMPLETED = "completed"


class Rect(BaseModel):
    left: int
    top: int
    right: int
    bottom: int

    @property
    def width(self) -> int:
        return max(1, self.right - self.left)

    @property
    def height(self) -> int:
        return max(1, self.bottom - self.top)


class NormalizedRect(BaseModel):
    left: float
    top: float
    width: float
    height: float


class MonitorSnapshot(BaseModel):
    device_id: str
    bounds: Rect
    work_area: Rect
    dpi: int = 96
    primary: bool = False


class DesktopSnapshot(BaseModel):
    guid: str
    name: str = ""
    ordinal: int


class FileReference(BaseModel):
    original_path: str
    asset_path: Optional[str] = None
    sha256: Optional[str] = None
    size: Optional[int] = None

    @field_validator("original_path")
    @classmethod
    def absolute_windows_path(cls, value: str) -> str:
        if not value:
            raise ValueError("file path cannot be empty")
        return value


class TerminalTabSnapshot(BaseModel):
    profile_guid: Optional[str] = None
    profile_name: str = ""
    starting_directory: Optional[str] = None
    title: str = ""
    index: int
    active: bool = False


class WindowResource(BaseModel):
    resource_id: str = Field(default_factory=lambda: str(uuid4()))
    kind: ResourceKind = ResourceKind.GENERIC
    title: str
    class_name: str
    executable: str
    argv: List[str] = Field(default_factory=list)
    working_directory: Optional[str] = None
    resource_uri: Optional[str] = None
    file: Optional[FileReference] = None
    desktop_guid: str = ""
    desktop_name: str = ""
    desktop_ordinal: int = 1
    monitor_device: str = ""
    rect: Rect
    normalized_rect: Optional[NormalizedRect] = None
    show_state: str = "normal"
    z_order: int = 0
    unsaved: bool = False
    enabled: bool = True
    copy_into_package: bool = False
    office_app: Optional[OfficeApplication] = None
    terminal_tabs: List[TerminalTabSnapshot] = Field(default_factory=list)
    capture_warnings: List[str] = Field(default_factory=list)
    metadata: Dict[str, Any] = Field(default_factory=dict)


class BrowserTab(BaseModel):
    url: str
    title: str = ""
    index: int
    active: bool = False
    pinned: bool = False
    group_key: Optional[str] = None


class BrowserGroup(BaseModel):
    key: str
    title: str = ""
    color: str = "grey"
    collapsed: bool = False


class BrowserWindowResource(BaseModel):
    resource_id: str = Field(default_factory=lambda: str(uuid4()))
    kind: ResourceKind = ResourceKind.BROWSER
    browser: str
    installation_id: str
    profile_label: str = ""
    title: str = ""
    desktop_guid: str = ""
    desktop_name: str = ""
    desktop_ordinal: int = 1
    monitor_device: str = ""
    rect: Rect
    normalized_rect: Optional[NormalizedRect] = None
    state: str = "normal"
    tabs: List[BrowserTab] = Field(default_factory=list)
    groups: List[BrowserGroup] = Field(default_factory=list)
    enabled: bool = True


class WorkspaceRevision(BaseModel):
    schema_version: int = SCHEMA_VERSION
    revision_id: str = Field(default_factory=lambda: utc_now().replace(":", "-").replace("+", "_"))
    captured_at: str = Field(default_factory=utc_now)
    scope: CaptureScope
    desktops: List[DesktopSnapshot] = Field(default_factory=list)
    monitors: List[MonitorSnapshot] = Field(default_factory=list)
    windows: List[WindowResource] = Field(default_factory=list)
    browser_windows: List[BrowserWindowResource] = Field(default_factory=list)
    notes: str = ""


class WorkspaceManifest(BaseModel):
    schema_version: int = SCHEMA_VERSION
    package_id: str = Field(default_factory=lambda: str(uuid4()))
    name: str
    status: WorkspaceStatus = WorkspaceStatus.PAUSED
    created_at: str = Field(default_factory=utc_now)
    updated_at: str = Field(default_factory=utc_now)
    current_revision: str
    revision_ids: List[str]
    source_os: str = "Windows"
    source_machine: str = ""


class RestoreItemResult(BaseModel):
    resource_id: str
    label: str
    status: str
    detail: str = ""


class RestoreReport(BaseModel):
    started_at: str = Field(default_factory=utc_now)
    finished_at: Optional[str] = None
    items: List[RestoreItemResult] = Field(default_factory=list)

    def finish(self) -> "RestoreReport":
        self.finished_at = utc_now()
        return self


class CapturedWorkspace(BaseModel):
    scope: CaptureScope
    desktops: List[DesktopSnapshot]
    monitors: List[MonitorSnapshot]
    windows: List[WindowResource]
    browser_windows: List[BrowserWindowResource]
    capture_warnings: List[str] = Field(default_factory=list)


def resource_file_path(resource: WindowResource) -> Optional[Path]:
    if resource.file:
        return Path(resource.file.original_path)
    if resource.resource_uri and not resource.resource_uri.startswith(("http://", "https://", "file://")):
        return Path(resource.resource_uri)
    return None
