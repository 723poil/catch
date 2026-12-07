"""알림 발신 앱 준비와 권한 확인이 UI를 막지 않게 관리한다."""

from concurrent.futures import Future, ThreadPoolExecutor

from src.application.notification_identity import NotificationBranding
from src.domain.notification_identity import NotificationIdentity


class NotificationIdentityController:
    """발신 앱을 앱 기본 이름·아이콘으로 한 번 준비하고 실패를 자동 반복하지 않는다."""

    def __init__(self, branding: NotificationBranding) -> None:
        """네이티브 파일·등록 구현을 주입하고 OS 권한은 요청하지 않는다."""
        self._branding = branding
        self._executor = ThreadPoolExecutor(
            max_workers=1, thread_name_prefix="notification-identity"
        )
        self._applying: Future[str] | None = None
        self._testing: Future[str] | None = None
        self._attempted = False
        self.applied: NotificationIdentity | None = None
        self.error: str | None = None
        self.badge = "준비 중"
        self.message = ""
        self._closed = False

    @property
    def busy(self) -> bool:
        """발신 앱 준비와 테스트의 동시 실행을 막는다."""
        return self._applying is not None or self._testing is not None

    def test(self) -> None:
        """준비에 실패했으면 다시 준비하고, 준비됐으면 테스트 알림을 요청한다."""
        if self._closed or self.busy:
            return
        if self.applied is None and self.error is not None:
            # 다음 tick에서 기본값 적용을 다시 시도한다.
            self._attempted = False
            self.error = None
            return
        if self.applied is None:
            return
        self.error = None
        self.message = "macOS에 테스트 알림 요청 중…"
        self._testing = self._executor.submit(self._branding.test)

    def tick(self) -> None:
        """작업 결과를 메인 스레드에 반영하고 처음 한 번만 기본 발신 앱을 준비한다."""
        if self._closed:
            return
        if self._testing is not None and self._testing.done():
            testing, self._testing = self._testing, None
            try:
                state = testing.result()
                self._show_result(state)
            except Exception:
                self._show_result("failed")

        if self._applying is not None and self._applying.done():
            applying, self._applying = self._applying, None
            try:
                state = applying.result()
                self.applied = NotificationIdentity()
                self._show_result(state)
            except Exception:
                self.applied = None
                self.badge = "준비 실패"
                self.error = "알림 앱을 준비하지 못했습니다. ‘알림 확인’을 눌러 다시 시도하세요."

        # 예전에 바꾼 이름·아이콘이 저장돼 있어도 앱 기본값으로 되돌린다.
        if self._attempted or self.busy:
            return

        self._attempted = True
        self.error = None
        self.message = "알림 앱 준비 중…"

        self._applying = self._executor.submit(self._prepare)

    def _prepare(self) -> str:
        """발신 앱을 등록한 뒤 사용자 입력 없이 권한만 읽는다."""
        self._branding.apply(NotificationIdentity(), 0)
        return self._branding.permission_status()

    def _show_result(self, state: str) -> None:
        """OS 권한과 발송 접수 결과를 구분해 표시한다."""
        self.badge, self.message = {
            "authorized": ("허용됨", "macOS 알림 권한이 허용되어 있습니다."),
            "not_determined": ("미결정", "‘알림 확인’을 눌러 macOS 알림 권한을 요청하세요."),
            "denied": (
                "권한 꺼짐",
                "시스템 설정 → 알림 → Catch에서 ‘알림 허용’을 켠 뒤 다시 확인하세요.",
            ),
            "requested": ("요청됨", "macOS가 테스트 알림 요청을 접수했습니다."),
            "unknown": ("확인 필요", "macOS의 응답을 확인하지 못했습니다. 알림 설정을 확인하세요."),
        }.get(state, ("확인 실패", "macOS 알림 상태를 확인하지 못했습니다. 다시 시도하세요."))
        self.error = self.message if state in {"failed", "unknown"} else None

    def close(self) -> None:
        """추가 작업을 중단하고 대기 중 작업을 취소한다."""
        self._closed = True
        self._executor.shutdown(wait=False, cancel_futures=True)
