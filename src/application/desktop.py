"""macOS 표현과 무관한 메뉴바 조회·수정 값과 연결 계약이다."""

from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

from src.application.date_inputs import parse_day
from src.domain.daily_work import (
    DayRecord,
    DeparturePolicy,
    DepartureResult,
    LeaveType,
    WorkRules,
    parse_clock,
    work_instant,
)


@dataclass(frozen=True)
class DayUpdate:
    """사용자가 읽은 날짜와 버전을 수정 요청에 고정한다."""

    day: str
    revision: int
    attendance: str | None
    leave: LeaveType
    plan: str

    def payload(self) -> dict[str, object]:
        """로컬 기록 API에 허용한 키만 전달한다."""
        return {
            "date": self.day,
            "revision": self.revision,
            "attendanceTime": self.attendance,
            "leaveType": self.leave.value,
            "plan": self.plan,
        }


@dataclass(frozen=True)
class DayView:
    """서버가 확정한 근무 기록과 계산 근거다."""

    update: DayUpdate
    departure: datetime | None
    state: str
    required_minutes: int | None
    lunch_minutes: int
    rules_configured: bool
    warnings: tuple[str, ...]
    rules: WorkRules | None = None
    actual_departure: datetime | None = None
    overtime: bool = False


@dataclass(frozen=True)
class MenuEntry:
    """메뉴에 필요한 표시값과 허용된 링크만 보유한다."""

    title: str
    detail: str
    url: str | None
    status: str | None = None
    deadline: str | None = None
    round_name: str | None = None
    source_id: str | None = None
    display_fields: tuple[tuple[str, str], ...] | None = None
    badge_field_indices: frozenset[int] = frozenset()
    parent_label: str | None = None


class DesktopClient(Protocol):
    """UI는 로컬 HTTP 구현을 알지 않고 조회·수정만 요청한다."""

    def fetch(self) -> DayView:
        """로컬 서버의 확정된 상태를 읽는다."""
        ...

    def save(self, update: DayUpdate) -> DayView:
        """저장 응답만 반환하며 실패 시 무조건 재전송하지 않는다."""
        ...


def preview_departure(
    update: DayUpdate, rules: WorkRules | None, *, policy: DeparturePolicy
) -> DepartureResult:
    """선택값의 예상시간만 계산하며 DB 기록이나 수정 버전을 바꾸지 않는다."""
    day = parse_day(update.day)
    arrival = work_instant(day, parse_clock(update.attendance) if update.attendance else None)
    return policy.calculate(
        DayRecord(day, update.revision, arrival, update.leave, update.plan, rules)
    )
