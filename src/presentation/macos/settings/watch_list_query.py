"""감시 목록의 조회 위치와 한 번의 읽기 결과를 관리한다."""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal

from src.application.notion_watch_desktop import InboxRow, PageRow, WatchClient

type Tab = Literal["inbox", "pages"]
type Rows = tuple[PageRow | InboxRow, ...]
type CursorPath = tuple[str | None, ...]


@dataclass(frozen=True)
class InboxPosition:
    """마지막으로 읽은 알림 페이지와 서버가 반환한 다음 커서를 보관한다."""

    path: CursorPath = (None,)
    next_cursor: str | None = None

    @property
    def older(self) -> CursorPath | None:
        """더 오래된 알림이 있으면 다음 요청에 사용할 이력을 만든다."""
        if self.next_cursor is None:
            return None

        return (*self.path, self.next_cursor)

    @property
    def newer(self) -> CursorPath | None:
        """첫 페이지에서는 멈추고 그 밖의 페이지에서는 직전 위치를 반환한다."""
        if len(self.path) == 1:
            return None

        return self.path[:-1]


@dataclass(frozen=True)
class WatchListResult:
    """같은 요청에서 읽은 행과 페이지 위치, 수집 주기를 묶는다."""

    rows: Rows
    position: InboxPosition
    interval_seconds: int | None


def read_watch_list(
    client: WatchClient, tab: Tab, path: CursorPath, mutation: Callable[[], None] | None
) -> WatchListResult:
    """변경이 있으면 먼저 실행하고 성공한 조회의 위치만 결과로 전달한다."""
    if mutation is not None:
        mutation()

    if tab == "pages":
        return WatchListResult(client.pages(), InboxPosition(), None)

    page = client.inbox(False, path[-1])
    return WatchListResult(page.items, InboxPosition(path, page.next_cursor), page.interval_seconds)
