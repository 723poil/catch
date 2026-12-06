"""개인 할 일의 화면·저장 계약과 입력 검증이다."""

from dataclasses import dataclass
from datetime import date
from typing import Protocol
from uuid import UUID


@dataclass(frozen=True)
class Todo:
    """식별자와 버전을 유지해 같은 제목의 항목도 독립적으로 편집한다."""

    id: UUID
    title: str
    done: bool
    revision: int
    day: date

    def __post_init__(self) -> None:
        """빈 제목과 제어 문자, 유효하지 않은 버전은 저장 전에 거부한다."""
        if (
            not self.title.strip()
            or len(self.title) > 200
            or any(ord(char) < 32 for char in self.title)
            or self.revision < 0
        ):
            raise ValueError("할 일 제목을 1~200자로 입력하세요.")


class TodoList(Protocol):
    """버전 0은 신규 항목이며 저장된 항목의 버전은 양수다."""

    def items(self, day: date | None = None) -> tuple[Todo, ...]:
        """미완료부터 작업일 오름차순, 같은 작업일이면 최근 등록순으로 조회한다."""
        ...

    def save(self, item: Todo) -> None:
        """읽었던 버전과 일치하는 항목만 반영한다."""
        ...

    def remove(self, key: UUID, revision: int) -> None:
        """선택한 버전의 항목만 삭제한다."""
        ...


class TodoConflict(Exception):
    """다른 편집이 먼저 반영된 항목의 덮어쓰기를 막는다."""
