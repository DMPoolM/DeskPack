from __future__ import annotations

import json
from pathlib import Path
from typing import Dict, Optional

from pydantic import BaseModel, Field

from .constants import CONFIG_PATH, DEFAULT_LIBRARY_DIR, LOCAL_DATA_DIR


class AppConfig(BaseModel):
    library_dir: str = str(DEFAULT_LIBRARY_DIR)
    copy_files_by_default: bool = False
    minimize_to_tray: bool = True
    trusted_packages: Dict[str, str] = Field(default_factory=dict)
    terminal_integration_enabled: bool = False
    terminal_original_first_window_preference: Optional[str] = None
    terminal_settings_backup_path: str = ""
    powershell_profile_backups: Dict[str, str] = Field(default_factory=dict)

    @property
    def library_path(self) -> Path:
        return Path(self.library_dir).expanduser()


def load_config(path: Path = CONFIG_PATH) -> AppConfig:
    try:
        return AppConfig.model_validate_json(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return AppConfig()


def save_config(config: AppConfig, path: Path = CONFIG_PATH) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(
        json.dumps(config.model_dump(mode="json"), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    temporary.replace(path)
    config.library_path.mkdir(parents=True, exist_ok=True)
    LOCAL_DATA_DIR.mkdir(parents=True, exist_ok=True)
