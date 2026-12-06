"""개인 할 일을 알림 수집과 독립된 SQLite 테이블에 저장한다."""

from datetime import date
from uuid import UUID

from src.application.todos import Todo, TodoConflict
from src.infrastructure.sqlite.connection import Database


class SQLiteTodos:
    """항목 단위 버전 비교와 변경을 같은 트랜잭션 안에서 처리한다."""

    def __init__(self, database: Database) -> None:
        """서버에서 준비한 업무 DB를 받는다."""
        self.database = database

    def items(self, day: date | None = None) -> tuple[Todo, ...]:
        """미완료부터 작업일 오름차순으로 읽고 같은 날짜는 최근 등록순으로 정렬한다."""
        query = "SELECT * FROM todos"
        if day is not None:
            query += " WHERE day=?"
        with self.database.transaction(read_only=True) as connection:
            return tuple(
                Todo(
                    UUID(row["id"]),
                    row["title"],
                    bool(row["done"]),
                    row["revision"],
                    date.fromisoformat(row["day"]),
                )
                for row in connection.execute(
                    query + " ORDER BY done ASC, day ASC, rowid DESC",
                    (day.isoformat(),) if day else (),
                )
            )

    def save(self, item: Todo) -> None:
        """기존 버전이 맞을 때만 제목과 완료 상태를 함께 확정한다."""
        with self.database.transaction() as connection:
            if item.revision == 0:
                result = connection.execute(
                    "INSERT INTO todos(id,title,done,revision,day) VALUES(?,?,?,1,?) ON CONFLICT DO NOTHING",
                    (str(item.id), item.title, item.done, item.day.isoformat()),
                )
            else:
                result = connection.execute(
                    "UPDATE todos SET title=?,done=?,day=?,revision=revision+1 WHERE id=? AND revision=?",
                    (item.title, item.done, item.day.isoformat(), str(item.id), item.revision),
                )
        if result.rowcount != 1:
            raise TodoConflict

    def remove(self, key: UUID, revision: int) -> None:
        """이미 변경된 행은 삭제하지 않는다."""
        with self.database.transaction() as connection:
            result = connection.execute(
                "DELETE FROM todos WHERE id=? AND revision=?", (str(key), revision)
            )
        if result.rowcount != 1:
            raise TodoConflict
