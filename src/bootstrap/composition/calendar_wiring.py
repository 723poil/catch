"""근무 달력에 개인 기록 저장소를 연결한다."""

from src.application.calendar import CalendarService
from src.bootstrap.clock import now
from src.bootstrap.environment import AppEnvironment
from src.infrastructure.sqlite.connection import Database
from src.infrastructure.sqlite.day_records import SQLiteDayStore


def build_calendar_service(environment: AppEnvironment) -> CalendarService | None:
    """Notion 계정 없이 개인 출퇴근 기록을 달력에서 조회한다."""
    if environment.database is None:
        return None
    return CalendarService(SQLiteDayStore(Database(environment.database)), now)
