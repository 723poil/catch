"""명시적인 로컬 DB 스키마 준비 명령을 실행한다."""

from collections.abc import Mapping

from src.bootstrap.app_settings import data_environment
from src.bootstrap.environment import ConfigError, database_path, required
from src.bootstrap.instance import coordination_lock
from src.infrastructure.sqlite.connection import Database
from src.infrastructure.sqlite.schema import migrate


async def run_storage(command: str, env: Mapping[str, str]) -> int:
    """데이터 위치 전환과 겹치지 않도록 저장 잠금을 잡고 마이그레이션한다."""
    if command != "migrate":
        raise ConfigError("지원하지 않는 저장 명령입니다.")
    with coordination_lock("storage", shared=True):
        database = Database(database_path(required(data_environment(env), "DATABASE_PATH")))
        await migrate(database)
    print("로컬 DB 준비 완료")
    return 0
