"""월별 개인 근무 달력을 구성한다."""

from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from typing import Protocol

from src.application.date_inputs import parse_month
from src.application.errors import QueryReadError
from src.application.work_records import WorkRecordItem
from src.domain.calendar import CALENDAR_GRID_DAYS, CalendarAttendance, CalendarMonth
from src.domain.work_dates import SEOUL


class CalendarRecordsReader(Protocol):
    """달력에는 개인 기록의 읽기 권한만 제공한다."""

    async def read_month(self, first: date, last: date) -> tuple[WorkRecordItem, ...]:
        """격자에 포함된 날짜 범위의 실제 기록만 읽는다."""
        ...


class CalendarClient(Protocol):
    """두 달력 화면은 조회 구현 대신 월별 읽기 계약을 사용한다."""

    def month(self, month: str | None = None) -> CalendarMonth:
        """현재 월 또는 지정한 월의 저장 자료만 읽는다."""
        ...


def calendar_span(month: str) -> tuple[date, date]:
    """일요일 시작 6주를 고정해 월 이동 시 격자가 흔들리지 않게 한다."""
    first, _ = parse_month(month)
    start = first - timedelta(days=(first.weekday() + 1) % 7)
    return start, start + timedelta(days=CALENDAR_GRID_DAYS - 1)


class CalendarService:
    """기록된 출퇴근과 휴가를 월별로 읽는다."""

    def __init__(self, records: CalendarRecordsReader, now: Callable[[], datetime]) -> None:
        """근무 기록 저장소와 시계를 주입한다."""
        self._records = records
        self._now = now

    async def month(self, month: str | None) -> CalendarMonth:
        """서울 날짜를 기준으로 달력 격자에 들어가는 실제 근무 기록을 조회한다."""
        now = self._now()
        if now.tzinfo is None:
            raise QueryReadError()
        today = now.astimezone(SEOUL).date()
        key = month or today.strftime("%Y-%m")
        first, last = calendar_span(key)
        records = await self._records.read_month(first, last)
        attendance = tuple(
            CalendarAttendance(
                record.day,
                record.arrival,
                record.departure,
                record.leave,
                record.overtime,
            )
            for record in records
        )
        return CalendarMonth(
            key, today, first, last, (), attendance, False, False, False, now.astimezone(UTC)
        )
