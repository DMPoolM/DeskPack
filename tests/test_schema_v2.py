import json
from pathlib import Path
import zipfile

from deskpack.constants import SCHEMA_VERSION
from deskpack.models import (
    CaptureScope,
    OfficeApplication,
    Rect,
    ResourceKind,
    TerminalTabSnapshot,
    WindowResource,
    WorkspaceManifest,
    WorkspaceRevision,
)
from deskpack.package_io import load_package


def test_terminal_fields_are_typed_in_schema_v2() -> None:
    tab = TerminalTabSnapshot(
        profile_guid="{61c54bbd-c2c6-5271-96e7-009a87ff44bf}",
        profile_name="Windows PowerShell",
        starting_directory=r"E:\\Study",
        title="Study",
        index=0,
        active=True,
    )
    resource = WindowResource(
        kind=ResourceKind.TERMINAL,
        title="Study",
        class_name="CASCADIA_HOSTING_WINDOW_CLASS",
        executable=r"C:\\Program Files\\WindowsApps\\WindowsTerminal.exe",
        rect=Rect(left=0, top=0, right=1000, bottom=700),
        office_app=OfficeApplication.POWERPOINT,
        terminal_tabs=[tab],
        capture_warnings=["state is stale"],
    )

    assert SCHEMA_VERSION == 2
    assert resource.terminal_tabs == [tab]
    assert resource.capture_warnings == ["state is stale"]


def test_loads_v1_package_and_normalizes_revision_to_v2(tmp_path: Path) -> None:
    revision = WorkspaceRevision(
        schema_version=1,
        revision_id="v1",
        scope=CaptureScope.CURRENT_DESKTOP,
    )
    manifest = WorkspaceManifest(
        schema_version=1,
        name="legacy",
        current_revision="v1",
        revision_ids=["v1"],
    )
    package = tmp_path / "legacy.wspack"
    with zipfile.ZipFile(package, "w") as archive:
        archive.writestr("manifest.json", json.dumps(manifest.model_dump(mode="json")))
        archive.writestr("revisions/v1.json", json.dumps(revision.model_dump(mode="json")))

    loaded = load_package(package)

    assert loaded.source_schema_version == 1
    assert loaded.manifest.schema_version == 2
    assert loaded.revision.schema_version == 2
