"""페이지 확인 결과와 알림함의 저장 경계를 정의한다."""

from dataclasses import dataclass, field
from typing import Protocol


# 수집 결과와 알림 목록은 같은 제목을 사용하고 아이콘은 화면에서 선택한다.
COMMENT_MENTION = "댓글 멘션"
BODY_MENTION = "본문 멘션"
TABLE_MENTION = "표 멘션"
PROPERTY_MENTION = "페이지 속성 멘션"
PAGE_UPDATE = "페이지 업데이트"
ASSIGNMENT = "담당자 지정"


@dataclass(frozen=True)
class WatchProperty:
    """비교용 속성 식별자와 실제 변경 때만 저장할 짧은 설명이다."""

    key: str = field(repr=False)
    version: str = field(repr=False)
    description: str = field(repr=False)


@dataclass(frozen=True)
class WatchEvent:
    """한 번의 조회 동안만 사용하는 관련 항목의 변경 식별자와 알림 내용이다."""

    version: str
    title: str = field(repr=False)
    body: str = field(repr=False)
    url: str = field(repr=False)
    occurred_at: str
    properties: tuple[WatchProperty, ...] = field(default=(), repr=False)


class WatchInbox(Protocol):
    """페이지 설정과 사용자 알림을 관리하는 저장 계약이다."""

    def interval(self, default: int) -> int | None:
        """등록 페이지가 있으면 적용할 수집 주기를 반환한다."""
        ...

    def set_interval(self, seconds: int) -> None:
        """등록 페이지에 적용할 공통 주기를 저장한다."""
        ...

    def pages(self) -> dict[str, str]:
        """현재 등록한 페이지 ID와 주소를 반환한다."""
        ...

    def add(self, url: str) -> None:
        """유효한 Notion 페이지를 등록한다."""
        ...

    def remove(self, page_id: str) -> None:
        """해당 페이지의 감시를 해제한다."""
        ...

    def inbox_page(
        self, archived: bool | None, before: str | None, limit: int = 50
    ) -> tuple[list[dict[str, object]], str | None]:
        """최신순으로 알림 한 페이지와 다음 조회 위치를 읽는다."""
        ...

    def mark_all_read(self) -> None:
        """기존 보관 상태를 유지하며 모든 알림을 읽음 처리한다."""
        ...

    def update(self, identifier: str, read: bool | None, archived: bool | None) -> None:
        """선택한 알림의 읽음 여부와 보관 여부를 수정한다."""
        ...
