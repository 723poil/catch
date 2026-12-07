"""이전 설치의 개인 근무 규칙만 읽는다."""

from src.application.settings.work_settings import Settings
from src.bootstrap.environment import ConfigError
from src.domain.daily_work import parse_rules
from src.infrastructure.sqlite.connection import Database


def load_work_settings(database: Database) -> Settings:
    """폐기된 수집 설정을 다시 준비하지 않고 기존 개인 근무 규칙을 이어받는다."""
    import json

    with database.transaction(read_only=True) as connection:
        row = connection.execute(
            "SELECT json_extract(payload, '$.workRules') FROM work_settings WHERE id=1"
        ).fetchone()
    if row is None or row[0] is None:
        return Settings(())
    try:
        return Settings((), work_rules=parse_rules(json.loads(row[0])))
    except (TypeError, ValueError):
        raise ConfigError("기존 근무 규칙을 확인하세요.") from None
