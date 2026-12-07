"""기록 창의 월별 조회·선택·명시적 저장 상태를 관리한다."""

from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass, replace
from datetime import date, datetime

from src.application.day_ports import DayInputError
from src.application.work_records import (
    WorkRecordCorrection,
    WorkRecordDetail,
    WorkRecordsClient,
    WorkRecordsMonth,
)
from src.application.workday import extra_work_label
from src.domain.daily_work import departure_due
from src.domain.work_dates import SEOUL

WEEKDAYS = ("월", "화", "수", "목", "금", "토", "일")


@dataclass(frozen=True)
class SelectedDayLabels:
    """한 선택 날짜에서 정한 날짜 제목과 추가근무 체크박스 문구다."""

    title: str
    tone: str
    work_label: str

    @property
    def work_tooltip(self) -> str:
        """체크박스 제목을 사용해 같은 근무 유형을 안내한다."""
        return f"{self.work_label} 여부를 기록합니다. 퇴근 예정 계산은 바뀌지 않습니다."


@dataclass(frozen=True)
class _RequestStatus:
    """같은 요청 상태를 배지에는 짧게, 하단에는 설명으로 표시한다."""

    label: str
    tone: str
    message: str


class WorkRecordsController:
    """조회 중 기존 목록을 보존하고 저장 실패·충돌 시 초안을 유지한다."""

    def __init__(self, client: WorkRecordsClient, on_saved: Callable[[date], None]) -> None:
        """별도 네트워크 작업자와 오늘 기록 갱신 콜백을 주입한다."""
        self._client, self._on_saved = client, on_saved
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="work-records")
        self._month_pending: Future[WorkRecordsMonth] | None = None
        self._month_error: str | None = None
        self._detail_pending: Future[WorkRecordDetail] | None = None
        self._save_pending: Future[WorkRecordDetail] | None = None
        self.month: WorkRecordsMonth | None = None
        self.detail: WorkRecordDetail | None = None
        self.selected: date | None = None
        self.dirty = False
        self.blocked = False
        self.error: str | None = None
        self.generation = 0
        self.month_generation = 0
        self._closed = False
        self.confirming = False

    @property
    def busy(self) -> bool:
        """조회·저장 중에는 다른 날짜의 입력이 섞이지 않게 한다."""
        return (
            self._month_pending is not None
            or self._detail_pending is not None
            or self._save_pending is not None
        )

    @property
    def empty_month_message(self) -> str | None:
        """표시할 행이 없을 때 월 조회의 진행 상태와 마지막 결과를 구분한다."""
        # 재조회 중이거나 실패해도 이미 표시한 행은 그대로 유지한다.
        if self.month is not None and self.month.items:
            return None
        if self._month_pending is not None:
            return "불러오는 중…"
        if self._month_error is not None:
            return self._month_error
        if self.month is not None:
            return "선택한 달에 출퇴근 기록이 없습니다."
        return None

    @property
    def saving(self) -> bool:
        """쓰기 진행과 단순 읽기를 별도 문구로 구분한다."""
        return self._save_pending is not None

    @property
    def editable(self) -> bool:
        """현재 선택 날짜의 버전을 읽은 뒤에만 수정한다."""
        return (
            self.detail is not None
            and self.detail.can_edit
            and self.detail.item.day == self.selected
            and not self.busy
            and not self.blocked
        )

    def load(self, month: str | None = None) -> None:
        """명시적 재조회에서만 실패한 초안을 확정값으로 되돌린다."""
        if self._closed or self.busy or self.dirty:
            return
        self.error = None
        self.blocked = False
        self._month_error = None
        self._month_pending = self._executor.submit(self._client.month, month)

    def refresh_displayed_month(self) -> None:
        """표시한 월을 다시 읽고 첫 조회는 서버 기준 이번 달을 사용한다."""
        self.load(self.month.month if self.month else None)

    def shift_month(self, amount: int) -> None:
        """조회된 월에서 지정한 개월 수만큼 이동한다."""
        target = self._target_month(amount)
        if target is not None:
            self.load(target)

    @property
    def can_navigate_months(self) -> bool:
        """월 자료가 있고 초안이나 진행 중인 요청이 없을 때 탐색을 허용한다."""
        return self.month is not None and not (self._closed or self.busy or self.dirty)

    def can_shift_month(self, amount: int) -> bool:
        """버튼 표시와 실제 이동에 같은 대상 월 판정을 적용한다."""
        return self._target_month(amount) is not None

    def _target_month(self, amount: int) -> str | None:
        """현재 상태와 지원하는 연월 범위에서 조회 가능한 대상만 반환한다."""
        month = self.month
        if month is None or not self.can_navigate_months:
            return None

        year, number = map(int, month.month.split("-"))
        target_year, zero_based_month = divmod(year * 12 + number - 1 + amount, 12)
        target_month = zero_based_month + 1
        # 버튼 표시와 조회 모두 최초 연월과 서버 기준 현재 월을 경계로 삼는다.
        if target_year < 1 or (target_year, target_month) > (month.today.year, month.today.month):
            return None

        return f"{target_year:04d}-{target_month:02d}"

    @property
    def can_reload(self) -> bool:
        """일반 초안을 보호하되 저장 결과 확인이 필요하면 명시적 재조회를 허용한다."""
        return not self._closed and not self.busy and (not self.dirty or self.blocked)

    def reload(self) -> None:
        """모호한 저장 결과를 명시적으로 다시 읽을 때만 초안을 초기화한다."""
        if not self.can_reload:
            return
        self.dirty = False
        self.refresh_displayed_month()

    def can_select_day(self, day: date) -> bool:
        """초안과 진행 중인 요청을 보호하고 현재 목록에 있는 날짜만 허용한다."""
        if self._closed or self.busy or self.dirty or self.month is None:
            return False

        # 같은 날짜도 월 재조회와 저장 실패 복구 때 상세 응답을 다시 읽어야 한다.
        return any(item.day == day for item in self.month.items)

    def select(self, day: date) -> None:
        """목록과 같은 기준으로 선택을 확인한 뒤 상세 조회를 시작한다."""
        if not self.can_select_day(day):
            return

        self.selected = day
        self.detail = None
        self.generation += 1
        self.error = None
        self.blocked = False
        self._detail_pending = self._executor.submit(self._client.detail, day)

    def edited(self, changed: bool) -> None:
        """자동 저장하지 않고 저장·취소 선택을 기다린다."""
        if self.editable:
            self.dirty = changed
            self.error = None

    @property
    def can_save(self) -> bool:
        """현재 선택에서 편집한 초안만 저장할 수 있다."""
        return not self._closed and self.editable and self.dirty

    @property
    def can_cancel(self) -> bool:
        """진행 중인 요청이 없을 때 초안을 취소하거나 실패한 상세 조회를 복구한다."""
        return not self._closed and not self.busy and (self.dirty or self.blocked)

    def cancel(self) -> None:
        """전송하지 않은 수정만 되돌리고 쓰기 결과 확인이 필요하면 재조회한다."""
        if not self.can_cancel:
            return

        self.dirty = False
        self.generation += 1
        if self.blocked and self.selected is not None:
            self.select(self.selected)
        else:
            self.error = None

    def save(self, value: WorkRecordCorrection) -> None:
        """선택 날짜·버전을 고정해 한 번만 저장한다."""
        if (
            not self.can_save
            or self.detail is None
            or value.day != self.selected
            or value.revision != self.detail.item.revision
        ):
            return
        self.error = None
        self._save_pending = self._executor.submit(self._client.save, value)

    @property
    def selected_day_labels(self) -> SelectedDayLabels:
        """현재 선택에서 날짜 제목과 색조, 추가근무 문구를 함께 정한다."""
        day = self.selected
        if day is None:
            return SelectedDayLabels("날짜를 선택하세요.", "label", "야근")

        # 상세 조회가 끝나기 전에도 현재 선택한 요일을 표시한다.
        weekday = day.weekday()
        title = f"{day.month}월 {day.day}일 {WEEKDAYS[weekday]}요일"
        tone = {5: "blue", 6: "red"}.get(weekday, "label")
        return SelectedDayLabels(title, tone, extra_work_label(day))

    @property
    def expected_departure_display(self) -> tuple[str, int]:
        """선택한 날짜의 서울 기준 퇴근 예정 문구와 글자 크기를 반환한다."""
        detail = self.detail
        if detail is None or detail.item.day != self.selected or detail.expected_departure is None:
            return "—", 18

        expected = detail.expected_departure.astimezone(SEOUL)
        # 당일 확정 범위를 벗어나면 버튼과 같은 판정으로 월·일도 표시한다.
        if detail.confirmation_blocked_reason is not None:
            return expected.strftime("%m/%d %H:%M"), 14
        return expected.strftime("%H:%M"), 18

    @property
    def confirmation_blocked_reason(self) -> str | None:
        """확정을 막는 현재 사유를 반환하고, 요청할 수 있으면 비워 둔다."""
        if self._closed:
            return "근무 기록 조회가 종료되었습니다."
        if self.busy:
            return self.message
        if self.blocked:
            return "선택한 기록을 다시 불러와 주세요."
        if self.dirty:
            return "바꾼 내용을 남기려면 ‘저장’을 누르세요."

        detail = self.detail
        if detail is None or detail.item.day != self.selected:
            return "확정할 날짜의 기록을 선택하세요."
        if not detail.can_edit:
            return "수정할 수 없는 기록입니다."
        if detail.item.departure is not None:
            return "이미 퇴근을 확정했습니다. 시간을 바꾸려면 수정한 뒤 ‘저장’을 누르세요."
        if reason := detail.confirmation_blocked_reason:
            return reason

        # 서버가 확인한 결과를 사용하고, 창을 연 뒤 예정 시각이 지난 경우도 반영한다.
        if detail.can_confirm or departure_due(
            detail.expected_departure, detail.item.day, datetime.now(SEOUL)
        ):
            return None
        if detail.expected_departure is not None:
            return "퇴근 예정 시각부터 확정할 수 있습니다."
        if detail.item.day.weekday() >= 5:
            if detail.item.revision == 0:
                return "휴무"
            return "주말 근무는 실제 퇴근시간을 입력하고 저장하세요."
        return "확정할 퇴근 예정 시각이 없습니다."

    @property
    def footer_message(self) -> str:
        """요청 상태와 오류를 우선 표시하고 평상시에는 확정 버튼의 사유를 공유한다."""
        if status := self._request_status:
            return status.message

        return self.confirmation_blocked_reason or ""

    @property
    def confirmation_button_state(self) -> tuple[bool, str]:
        """한 번 확인한 차단 사유로 확정 버튼의 활성 여부와 도움말을 함께 정한다."""
        reason = self.confirmation_blocked_reason
        if reason is not None:
            return False, reason
        return True, "퇴근 예정 시각을 실제 퇴근 시간으로 기록합니다."

    @property
    def can_confirm(self) -> bool:
        """버튼의 비활성 사유가 없을 때만 확정 요청을 허용한다."""
        enabled, _ = self.confirmation_button_state
        return enabled

    def confirm(self) -> None:
        """수정 저장과 구분된 버튼에서 선택 버전의 퇴근 예정시간을 확정한다."""
        if not self.can_confirm or self.detail is None:
            return
        self.error = None
        self.confirming = True
        item = self.detail.item
        self._save_pending = self._executor.submit(self._client.confirm, item.day, item.revision)

    def tick(self) -> None:
        """메인 스레드에서만 응답과 선택을 갱신한다."""
        if self._closed:
            return
        if self._month_pending is not None and self._month_pending.done():
            future, self._month_pending = self._month_pending, None
            try:
                self.month = future.result()
                self.month_generation += 1
                self.detail = None
                selected = (
                    self.selected
                    if self.selected in {item.day for item in self.month.items}
                    else self.month.items[0].day
                    if self.month.items
                    else None
                )
                self.selected = selected
                self.generation += 1
                if selected is not None:
                    self.select(selected)
            except Exception:
                self._month_error = "월별 기록을 불러오지 못했습니다. 다시 불러와 주세요."
                self.error = self._month_error
        if self._detail_pending is not None and self._detail_pending.done():
            pending, self._detail_pending = self._detail_pending, None
            try:
                self.detail = pending.result()
                self.generation += 1
            except Exception:
                self.blocked = True
                self.error = "선택한 기록을 불러오지 못했습니다. 다시 불러와 주세요."

        if self._save_pending is None or not self._save_pending.done():
            return

        saving, self._save_pending = self._save_pending, None
        confirming, self.confirming = self.confirming, False
        try:
            self.detail = saving.result()
            self.generation += 1
            self.dirty = False
            if self.month is not None:
                self.month = replace(
                    self.month,
                    items=tuple(
                        self.detail.item if item.day == self.detail.item.day else item
                        for item in self.month.items
                    ),
                )
                self.month_generation += 1
            self._on_saved(self.detail.item.day)
        except DayInputError:
            self.error = (
                "퇴근 예정시간이 지난 기록만 확정할 수 있습니다."
                if confirming
                else (
                    "출근·퇴근·휴가를 확인하세요. 퇴근은 출근 이후·현재 시각 이전으로 입력하세요."
                )
            )
        except Exception:
            self.blocked = True
            self.error = (
                "다시 불러와 퇴근이 확정됐는지 확인하세요."
                if confirming
                else "다시 불러와 기록이 저장됐는지 확인하세요."
            )

    @property
    def _request_status(self) -> _RequestStatus | None:
        """배지와 하단 모두 오류를 우선하고 확정 요청을 일반 저장과 구분한다."""
        if self.error:
            return _RequestStatus("확인 필요", "orange", self.error)
        if self.confirming:
            return _RequestStatus("확정 중", "blue", "확정 중…")
        if self.saving:
            return _RequestStatus("저장 중", "blue", "저장 중…")
        if self.busy:
            return _RequestStatus("조회 중", "blue", "불러오는 중…")
        return None

    @property
    def status_badge(self) -> tuple[str, str]:
        """요청 상태가 없으면 현재 선택의 초안과 실제 기록을 표시한다."""
        if status := self._request_status:
            return status.label, status.tone
        if self.dirty:
            return "수정 중", "blue"

        detail = self.detail
        if detail is None or detail.item.day != self.selected:
            return "미기록", "neutral"
        if detail.item.departure is not None:
            return "확정됨", "green"
        if detail.expected_departure is not None:
            return "미확정", "neutral"
        if detail.item.revision:
            return "저장됨", "neutral"
        return "미기록", "neutral"

    @property
    def message(self) -> str:
        """진행·실패·미저장 상태를 짧게 표시한다."""
        if status := self._request_status:
            return status.message
        if self.dirty:
            return "수정 중 · 저장 또는 취소"
        if self.detail is None:
            return "날짜를 선택하세요."
        return self.status_badge[0]

    def close(self) -> None:
        """앱 종료 시 추가 조회·저장을 중단한다."""
        self._closed = True
        self._executor.shutdown(wait=False, cancel_futures=True)
