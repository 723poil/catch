"""소스 편집 화면에서 요청한 표 목록과 칼럼을 백그라운드로 조회한다."""

from concurrent.futures import Future, ThreadPoolExecutor

from src.application.settings.source_settings_contracts import (
    SourceSchema,
    SourceSettingsClient,
    SourceSettingsError,
    SourceTable,
)


class SourceLookup:
    """두 조회를 한 작업자에서 실행하고 완료한 결과만 호출자에게 넘긴다."""

    def __init__(self, client: SourceSettingsClient) -> None:
        """화면을 열 때는 요청을 보내지 않고 작업 상태만 준비한다."""
        self._client = client
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="source-columns")
        self._tables: Future[tuple[SourceTable, ...]] | None = None
        self._schema: Future[tuple[SourceSchema, ...]] | None = None
        self._reference = ""

    @property
    def listing(self) -> bool:
        """목록 결과를 화면이 가져갈 때까지 중복 요청을 막는다."""
        return self._tables is not None

    @property
    def inspecting(self) -> bool:
        """칼럼 조회가 입력을 잠가야 하는지 반환한다."""
        return self._schema is not None

    def list_tables(self) -> None:
        """다른 조회가 진행 중이면 새 목록 요청을 제출하지 않는다."""
        if not self.listing and not self.inspecting:
            self._tables = self._executor.submit(self._client.tables, "notion")

    def inspect(self, reference: str, *, rounds: bool) -> None:
        """칼럼 결과에 요청 당시 주소를 연결하고 앞선 목록 조회 뒤에 실행한다."""
        if not self.inspecting:
            self._schema = self._executor.submit(
                self._client.inspect, "notion", reference, rounds=rounds
            )
            self._reference = reference

    def take_tables(self) -> tuple[SourceTable, ...] | None:
        """미완료와 빈 목록을 구분하고 완료한 결과는 한 번만 전달한다."""
        pending = self._tables
        if pending is None or not pending.done():
            return None
        self._tables = None
        return _result(pending, "표 목록을 읽지 못했습니다.")

    def take_schema(self) -> tuple[str, tuple[SourceSchema, ...]] | None:
        """조회 당시 주소와 칼럼 목록을 반환하고 실패해도 다음 요청을 허용한다."""
        pending = self._schema
        if pending is None or not pending.done():
            return None
        self._schema = None
        return self._reference, _result(pending, "칼럼 조회에 실패했습니다.")

    def close(self) -> None:
        """대기 중인 작업을 취소하고 실행 중인 요청이 화면 종료를 막지 않게 한다."""
        self._executor.shutdown(wait=False, cancel_futures=True)


def _result[T](pending: Future[T], message: str) -> T:
    """편집 오류 문구를 보존하고 예기치 않은 실패는 조회별 안내로 변환한다."""
    try:
        return pending.result()
    except SourceSettingsError:
        raise
    except Exception:
        raise SourceSettingsError(message) from None
