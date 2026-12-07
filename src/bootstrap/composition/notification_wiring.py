"""현재 앱에서 전달하는 알림과 채널을 연결한다."""

from src.bootstrap.environment import AppEnvironment
from src.bootstrap.notification_channels import CHANNELS
from src.infrastructure.sqlite.connection import Database
from src.infrastructure.sqlite.notifications import SQLiteNotifications


def build_notifications(environment: AppEnvironment) -> SQLiteNotifications | None:
    """폐기된 소스의 대기 작업을 발송하지 않도록 빈 소스 범위를 명시한다."""
    if environment.database is None:
        return None
    return SQLiteNotifications(
        Database(environment.database),
        source_keys=(),
        channels=tuple(channel.key for channel in CHANNELS),
    )
