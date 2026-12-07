"""출시된 구버전의 검증용 DB를 구성한다."""

from pathlib import Path

from src.infrastructure.sqlite.connection import Database
from src.infrastructure.sqlite.schema_versions import PORTABLE_SCHEMAS


def prior_database(path: Path, version: int) -> Database:
    """출시한 기준 DDL과 이력으로 해당 버전을 직접 만든다."""
    database = Database(str(path))
    database.prepare()
    with database.transaction() as connection:
        for statement in PORTABLE_SCHEMAS[version]:
            connection.execute(statement)
        connection.executemany(
            "INSERT INTO schema_versions VALUES(?)", ((i,) for i in range(1, version + 1))
        )
    return database
