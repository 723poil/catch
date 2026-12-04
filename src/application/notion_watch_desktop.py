"""데스크톱에서 페이지 감시와 알림함을 조작하는 계약이다."""

from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class PageRow:
    """감시 설정에 표시할 페이지다."""

    id: str
    url: str


@dataclass(frozen=True)
class InboxRow:
    """읽음과 보관 상태가 포함된 변경 알림이다."""

    id: str
    title: str
    body: str
    url: str
    occurred_at: str
    read: bool
    archived: bool


@dataclass(frozen=True)
class InboxPage:
    """현재 페이지에 보일 알림과 더 이전 페이지의 커서다."""

    items: tuple[InboxRow, ...]
    next_cursor: str | None


class WatchClient(Protocol):
    """현재 사용자의 로컬 감시 설정과 알림함을 제공한다."""

    def pages(self) -> tuple[PageRow, ...]:
        """등록한 페이지를 조회한다."""
        ...

    def inbox(self, archived: bool, before: str | None = None) -> InboxPage:
        """보관 여부에 해당하는 알림을 조회한다."""
        ...

    def add(self, url: str) -> None:
        """주소로 감시 페이지를 등록한다."""
        ...

    def remove(self, identifier: str) -> None:
        """선택한 페이지 감시를 해제한다."""
        ...

    def mark_all_read(self) -> None:
        """보관함을 제외한 받은 알림을 모두 읽음 처리한다."""
        ...

    def update(
        self, identifier: str, *, read: bool | None = None, archived: bool | None = None
    ) -> None:
        """지정한 알림 상태만 변경한다."""
        ...
