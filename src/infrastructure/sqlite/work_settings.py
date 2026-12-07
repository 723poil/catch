"""수집 연결·이동 주소·회사 규칙을 하나의 SQLite JSON 문서로 저장한다."""

import json
import sqlite3

from src.application.notion_page_links import page_url
from src.application.settings.category_upgrade import upgrade_category_preferences
from src.application.settings.work_settings import (
    Settings,
    WorkSettingsDocument,
    WorkSettingsError,
    is_initial_document,
    parse_settings,
    source_documents,
)
from src.application.settings.work_settings_upgrade import (
    settings_up_to_date,
    upgrade_work_settings,
)
from src.domain.source_display import SOURCE_CHANNELS
from src.domain.source_fingerprints import source_fingerprint
from src.infrastructure.sqlite.connection import Database
from src.infrastructure.sqlite.preference_document import read_preferences, write_preferences


def _migration_status_options(
    connection: sqlite3.Connection, settings: Settings
) -> dict[str, tuple[str, ...]]:
    """같은 상태 칼럼으로 수집한 실제 원본 이름과 저장된 선택지를 이전에 사용한다."""
    result = {}
    for source in settings.sources:
        if source.kind != "task" or "status" not in source.properties:
            continue
        # 구버전 DB는 스키마 선택지 없이 행에 쓰인 상태만 남아 있을 수 있다.
        rows = connection.execute(
            """SELECT json_extract(payload, '$.status') AS name FROM item_snapshots
               WHERE source_id=?1 AND mapping_hash=?2 AND json_type(payload,'$.status')='text'
               UNION SELECT option.value FROM source_status_options AS options
               JOIN work_source_state AS state USING(source_id), json_each(options.options_json) AS option
               WHERE options.source_id=?1 AND state.mapping_hash=?2 AND option.type='text'
               ORDER BY 1""",
            (source.source_id, source_fingerprint(source)),
        )
        result[source.source_id] = tuple(row[0] for row in rows if row[0].strip())
    return result


def read_work_settings_row(connection: sqlite3.Connection) -> tuple[int, str | bytes] | None:
    """같은 행에서 확인한 버전과 아직 해석하지 않은 저장 원문을 반환한다."""
    row = connection.execute("SELECT revision,payload FROM work_settings WHERE id=1").fetchone()
    if row is None:
        return None
    revision, encoded = row["revision"], row["payload"]
    if type(revision) is not int or revision < 1 or not isinstance(encoded, (str, bytes)):
        raise WorkSettingsError("invalid")
    return revision, encoded


def validate_work_document(
    revision: int, encoded: str | bytes
) -> tuple[WorkSettingsDocument, Settings]:
    """원본 문서와 매핑을 함께 검증하고 손상된 자료를 기본값으로 바꾸지 않는다."""
    raw: object = json.loads(encoded)
    if not isinstance(raw, dict) or any(not isinstance(key, str) for key in raw):
        raise WorkSettingsError("invalid")
    payload: dict[str, object] = {key: value for key, value in raw.items()}
    settings = parse_settings(payload)
    return WorkSettingsDocument(revision, payload), settings


def _read_validated(connection: sqlite3.Connection) -> tuple[WorkSettingsDocument, Settings] | None:
    """저장된 행이 있을 때만 업무 설정을 검증한다."""
    row = read_work_settings_row(connection)
    return validate_work_document(*row) if row is not None else None


def read_document(connection: sqlite3.Connection) -> WorkSettingsDocument | None:
    """원본 문서만 필요한 호출자에게도 검증한 자료를 반환한다."""
    stored = _read_validated(connection)
    return stored[0] if stored is not None else None


def _write(connection: sqlite3.Connection, revision: int, payload: dict[str, object]) -> Settings:
    """저장할 문서를 검증하고 같은 트랜잭션의 후속 처리에 검증값을 돌려준다."""
    settings = parse_settings(payload)
    connection.execute(
        "INSERT INTO work_settings(id,revision,payload) VALUES(1,?,?) "
        "ON CONFLICT(id) DO UPDATE SET revision=excluded.revision,payload=excluded.payload",
        (revision, json.dumps(payload, ensure_ascii=False)),
    )
    return settings


class SQLiteWorkSettings:
    """기존 업무 설정을 읽고 저장 버전을 보존하며 이전한다."""

    def __init__(self, database: Database) -> None:
        """이전 업무 설정을 읽고 변환할 DB를 주입한다."""
        self._database = database

    def read(self) -> WorkSettingsDocument | None:
        """일반 실행은 설정 문서만 읽고 파일을 생성하거나 이전하지 않는다."""
        stored = self.read_validated()
        return stored[0] if stored is not None else None

    def read_validated(self) -> tuple[WorkSettingsDocument, Settings] | None:
        """편집기는 읽기 트랜잭션에서 검증한 매핑으로 같은 버전의 화면을 구성한다."""
        with self._database.transaction(read_only=True) as connection:
            return _read_validated(connection)

    def initialize(
        self, payload: dict[str, object], *, replace_initial: bool = False
    ) -> WorkSettingsDocument:
        """최초 한 번만 기존 JSON과 화면에서 수정한 링크를 함께 이전한다."""
        settings = parse_settings(payload)
        sources = source_documents(payload)
        with self._database.transaction() as connection:
            current = read_document(connection)
            if current is not None and not (replace_initial and is_initial_document(current)):
                return current
            legacy = connection.execute(
                "SELECT revision,payload FROM notion_page_link_preferences WHERE id=1"
            ).fetchone()
            revision = current.revision + 1 if current else 1
            if legacy is not None:
                links: object = json.loads(legacy["payload"])
                if (
                    not isinstance(links, dict)
                    or type(legacy["revision"]) is not int
                    or legacy["revision"] < 1
                    or any(not isinstance(key, str) or not key for key in links)
                ):
                    raise WorkSettingsError("invalid")
                for value in links.values():
                    page_url(value)
                # 파일보다 최근인 화면 저장값을 우선하고 이전 응답의 버전보다 높인다.
                revision = max(revision, legacy["revision"] + 1)
                for source, mapping in zip(sources, settings.sources, strict=True):
                    source["dataSourceId"] = mapping.origin
                    if mapping.source_id in links:
                        url = page_url(links[mapping.source_id])
                        if url is None:
                            source.pop("pageUrl", None)
                        else:
                            source["pageUrl"] = url
            document = {**payload, "sources": sources}
            _write(connection, revision, document)
        return WorkSettingsDocument(revision, document)

    def prepare_categories(self) -> tuple[WorkSettingsDocument, Settings] | None:
        """이전 그룹·표시·알림 선택을 서버 시작 전에 원자적으로 이전한다."""
        stored = self.read_validated()
        if stored is None:
            return None
        observed, settings = stored
        if settings_up_to_date(observed, settings):
            return stored
        with self._database.transaction() as connection:
            latest = _read_validated(connection)
            if latest is None:
                return None
            # 읽기 잠금을 놓은 뒤 다른 창이 저장했을 수 있어 방금 읽은 버전을 이전한다.
            current, settings = latest
            preferences = read_preferences(connection, SOURCE_CHANNELS)
            statuses = (
                _migration_status_options(connection, settings)
                if current.payload.get("classificationVersion") not in (3, 4)
                else {}
            )
            upgrade = upgrade_work_settings(current, preferences, statuses)
            if upgrade is None:
                return latest
            document = upgrade.document
            settings = _write(connection, document.revision, document.payload)
            if upgrade.category_keys is not None:
                if upgrade.category_keys or preferences.revision > 0:
                    write_preferences(
                        connection,
                        upgrade_category_preferences(preferences, upgrade.category_keys, settings),
                    )
            return document, settings
