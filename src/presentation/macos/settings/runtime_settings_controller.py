"""일반 설정 편집기의 값과 상태 타입을 연결한다."""

from src.application.settings.runtime_settings_service import (
    RuntimeSettingsState,
)
from src.domain.runtime_settings import RuntimeSettings
from src.presentation.macos.settings.settings_editor import SettingsEditor


class RuntimeSettingsController(SettingsEditor[RuntimeSettings, RuntimeSettingsState]):
    """일반·Notion 설정 화면의 편집 제어기다."""
