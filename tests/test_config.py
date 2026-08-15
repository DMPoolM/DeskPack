from deskpack.config import AppConfig


def test_terminal_integration_metadata_has_backward_compatible_defaults() -> None:
    config = AppConfig.model_validate({})

    assert config.terminal_integration_enabled is False
    assert config.terminal_original_first_window_preference is None
    assert config.terminal_settings_backup_path == ""
    assert config.powershell_profile_backups == {}
