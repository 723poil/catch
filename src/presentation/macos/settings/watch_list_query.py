"""감시 목록과 화면에 가까운 알림 두 페이지를 읽는다."""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal

from src.application.notion_watch_desktop import InboxPage, InboxRow, PageRow, WatchClient

type Tab = Literal["inbox", "pages"]
type Rows = tuple[PageRow | InboxRow, ...]


@dataclass(frozen=True)
class WatchListResult:
    """되돌아갈 커서만 남기고 본문은 인접한 두 페이지까지 보관한다."""

    history: tuple[str | None, ...] = (None,)
    pages: tuple[InboxPage, ...] = ()
    registered: tuple[PageRow, ...] = ()

    @property
    def rows(self) -> Rows:
        """현재 창에서 위에서 아래로 보이는 순서를 반환한다."""
        return self.registered or tuple(row for page in self.pages for row in page.items)


def read_watch_list(
    client: WatchClient,
    tab: Tab,
    current: WatchListResult,
    direction: int,
    mutation: Callable[[], None] | None,
) -> WatchListResult:
    """경계 이동은 한 페이지만 읽고 새로 고침은 현재 범위를 다시 읽는다."""
    if mutation is not None:
        mutation()
    if tab == "pages":
        return WatchListResult(registered=client.pages())

    history = current.history
    pages = current.pages
    if direction > 0 and pages and (cursor := pages[-1].next_cursor) is not None:
        page = client.inbox(False, cursor)
        if len(pages) == 2:
            history = (*history, pages[0].next_cursor)
        return WatchListResult(history, (*pages[-1:], page))
    if direction < 0 and len(history) > 1:
        # 앞 페이지가 갱신됐을 수 있으므로 새 경계에서 인접 페이지도 다시 읽는다.
        history = history[:-1]

    first = client.inbox(False, history[-1])
    if len(pages) == 2 and first.next_cursor is not None:
        return WatchListResult(history, (first, client.inbox(False, first.next_cursor)))
    return WatchListResult(history, (first,))
