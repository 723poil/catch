"""메뉴바에서 개인 할 일 API에 연결한다."""

from datetime import date
from uuid import UUID

from src.application.todos import Todo
from src.infrastructure.local_api_client.local_http import local_client


class TodoApi:
    """로컬 인증 정보는 요청 경계에서만 사용한다."""

    def __init__(self, address: str, token: str) -> None:
        """검증된 서비스 주소와 토큰을 받는다."""
        self.address, self.token = address, token

    def items(self, day: date | None = None) -> tuple[Todo, ...]:
        """검증된 목록만 화면의 마지막 성공 결과로 반영한다."""
        with local_client(self.address, self.token, timeout=3) as client:
            response = client.get("/v1/todos", params={"day": day.isoformat()} if day else {})
            response.raise_for_status()
            raw: object = response.json()
        if not isinstance(raw, list):
            raise ValueError
        rows = []
        for row in raw:
            if not isinstance(row, dict) or not isinstance(row.get("day"), str):
                raise ValueError
            key, title, done, rev = (row.get(name) for name in ("id", "title", "done", "revision"))
            if (
                not isinstance(key, str)
                or not isinstance(title, str)
                or type(done) is not bool
                or type(rev) is not int
                or rev < 1
            ):
                raise ValueError
            work_day = date.fromisoformat(row["day"])
            if day is not None and work_day != day:
                raise ValueError
            rows.append(Todo(UUID(key), title, done, rev, work_day))
        return tuple(rows)

    def save(self, item: Todo) -> None:
        """제목과 완료 상태를 같은 버전 조건으로 보낸다."""
        with local_client(self.address, self.token, timeout=3) as client:
            client.put(
                f"/v1/todos/{item.id}",
                json={
                    "title": item.title,
                    "done": item.done,
                    "revision": item.revision,
                    "day": item.day.isoformat(),
                },
            ).raise_for_status()

    def remove(self, key: UUID, revision: int) -> None:
        """현재 선택한 항목의 삭제만 요청한다."""
        with local_client(self.address, self.token, timeout=3) as client:
            client.delete(f"/v1/todos/{key}", params={"revision": revision}).raise_for_status()
