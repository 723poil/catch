"""메뉴바 할 일 목록의 비동기 요청과 마지막으로 확인된 결과를 관리한다."""

from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from functools import partial

from src.application.todos import Todo, TodoList


class TodoListController:
    """한 번에 한 요청만 실행하고 쓰기 이후의 조회까지 완료돼야 목록을 교체한다."""

    def __init__(self, client: TodoList) -> None:
        """할 일 탭을 열기 전까지 조회하지 않는다."""
        self._client = client
        self._worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix="todos")
        self._future: Future[tuple[Todo, ...]] | None = None
        self.rows: tuple[Todo, ...] = ()
        self.pending_write = False
        self.failed = False

    @property
    def busy(self) -> bool:
        """응답을 화면에서 반영하기 전까지 중복 요청을 막는다."""
        return self._future is not None

    def load(self) -> bool:
        """저장 결과가 불명확해도 읽기만 다시 요청한다."""
        return self._start(None)

    def save(self, item: Todo) -> bool:
        """추가·수정·완료 변경을 같은 버전 계약으로 저장한다."""
        return self._start(partial(self._client.save, item))

    def remove(self, item: Todo) -> bool:
        """삭제를 확인한 시점의 항목과 버전을 전달한다."""
        return self._start(partial(self._client.remove, item.id, item.revision))

    def _start(self, mutation: Callable[[], None] | None) -> bool:
        """변경에 성공한 뒤 같은 작업자에서 확정 목록을 조회한다."""
        if self.busy:
            return False

        def request() -> tuple[Todo, ...]:
            """쓰기가 실패하면 목록을 교체하거나 쓰기를 재전송하지 않는다."""
            if mutation is not None:
                mutation()

            return self._client.items()

        self._future = self._worker.submit(request)
        self.pending_write = mutation is not None
        return True

    def poll(self) -> bool:
        """완료된 응답만 한 번 반영하고 실패 시 마지막 정상 목록을 보존한다."""
        future = self._future
        if future is None or not future.done():
            return False

        try:
            self.rows = future.result()
            self.failed = False
        except Exception:
            self.failed = True

        self._future = None
        self.pending_write = False
        return True

    def close(self) -> None:
        """진행 중인 변경은 마치도록 두고 작업자를 정리한다."""
        self._worker.shutdown(wait=False)
