"""네이티브 UI와 단일 네트워크 작업자 사이의 상태를 관리한다."""

from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import replace

from src.application.day_ports import DayConflictError, DayInputError
from src.application.desktop import DayUpdate, DayView, DesktopClient
from src.application.errors import StatusReadError


class DesktopController:
    """작업자는 값만 반환하고 GUI 갱신은 poll을 호출한 메인 루프에서 한다."""

    def __init__(self, client: DesktopClient, day: str) -> None:
        """구체 HTTP 구현 대신 주입한 로컬 연결 계약만 사용한다."""
        self._client = client
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="menubar-api")
        self._pending: Future[DayView] | None = None
        self._closed = False
        self.snapshot: DayView | None = None
        self.error: str | None = None
        self.connected = False
        self.conflict = False
        self.draft: DayUpdate | None = None
        self.operation = ""
        self.day = day
        self._request_day = day
        self._last_edit = 0.0
        self._save_blocked = False

    @property
    def dirty(self) -> bool:
        """저장 응답으로 확인되지 않은 최신 입력이 남았는지 반환한다."""
        return self.draft is not None

    def edit(self, update: DayUpdate, now: float) -> None:
        """저장 중 원래 값으로 되돌린 경우에도 최신 선택을 유지한다."""
        if not self.accepts_input or self.snapshot is None or update.day != self.day:
            return

        saving = self.busy and self.operation == "save"
        self.draft = (
            update if saving or self._save_blocked or update != self.snapshot.update else None
        )
        self._last_edit = now

    def autosave(self, now: float) -> bool:
        """마지막 편집 후 350ms가 지나면 실패하지 않은 초안을 한 번 전송한다."""
        if self.draft is None or self._save_blocked or now - self._last_edit < 0.35:
            return False
        return self.save(self.draft)

    def advance_day(self, day: str) -> bool:
        """서울 날짜가 바뀌면 이전 날짜의 입력과 확정 상태를 비운다."""
        if self.day == day:
            return False
        self.day = day
        self.draft = None
        self.snapshot = None
        self._save_blocked = False
        self.connected = False
        self.conflict = False
        self.error = None
        return True

    @property
    def busy(self) -> bool:
        """완료 결과를 메인 스레드에서 반영할 때까지 새 요청을 막는다."""
        return self._pending is not None

    @property
    def accepts_input(self) -> bool:
        """저장 중 재편집은 허용하고 실패 복구 조회 중에는 입력을 잠근다."""
        recovering = self._save_blocked and self.busy and self.operation == "fetch"
        return self.connected and not self.conflict and not self._closed and not recovering

    @property
    def can_edit(self) -> bool:
        """연결·버전이 확인된 화면에서만 수정한다."""
        return (
            self.connected
            and self.snapshot is not None
            and not self.busy
            and not self.conflict
            and not self._closed
        )

    def refresh(self, *, manual: bool = False) -> bool:
        """이미 요청이 있으면 다음 조회를 큐에 쌓지 않는다."""
        if self.busy or self._closed:
            return False
        if self._save_blocked and not manual:
            return False
        self._request_day = self.day
        self.operation = "fetch"
        self._pending = self._executor.submit(self._client.fetch)
        return True

    def save(self, update: DayUpdate) -> bool:
        """확인한 날짜·버전과 초안을 유지하고 서버 저장 결과를 기다린다."""
        if not self.can_edit or self._save_blocked or update.day != self.day:
            return False
        self.draft = update
        self._request_day = self.day
        self.operation = "save"
        self._pending = self._executor.submit(self._client.save, update)
        return True

    def poll(self) -> bool:
        """작업 결과만 회수하며 실패를 성공 화면이나 빈 기록으로 바꾸지 않는다."""
        future = self._pending
        if future is None or not future.done() or self._closed:
            return False
        self._pending = None
        # 자정 전에 시작한 요청은 성공·실패 모두 새 날짜에 반영하지 않는다.
        if self._request_day != self.day:
            return True

        try:
            snapshot = future.result()
            if snapshot.update.day != self.day:
                self._save_blocked = self._save_blocked or self.operation == "save"
                self.connected = False
                self.error = "오늘 기록을 다시 불러와 주세요."
                return True

            self.snapshot = snapshot
            if self.operation == "save" and self.draft is not None:
                # 응답의 버전과 서버 소유 필드는 유지하고 최신 편집값만 이어 붙인다.
                latest = replace(
                    snapshot.update, attendance=self.draft.attendance, leave=self.draft.leave
                )
                self.draft = latest if latest != snapshot.update else None
            elif self._save_blocked:
                # 수동 재조회가 성공해야 실패한 초안을 확정 기록으로 교체한다.
                self.draft = None
                self._save_blocked = False
            self.connected = True
            self.conflict = False
            self.error = None
        except DayConflictError as error:
            self.conflict = True
            self.error = str(error)
        except DayInputError as error:
            self.error = str(error)
        except StatusReadError as error:
            self.connected = False
            self.error = str(error)
        except Exception:
            self.connected = False
            self.error = "상태를 확인하지 못했습니다. 로컬 앱 연결을 확인하세요."
        if self.operation == "save" and self.error is not None:
            self._save_blocked = True
        return True

    def close(self) -> None:
        """추가 요청을 차단하고 대기 중 작업을 취소한다."""
        self._closed = True
        self._executor.shutdown(wait=False, cancel_futures=True)
