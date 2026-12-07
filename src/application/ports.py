"""개인 MCP가 사용하는 읽기 전용 조회 계약이다."""

from typing import Protocol


class McpQueryReader(Protocol):
    """MCP 도구에서 허용하는 개인 조회 계약이다."""

    async def read_status(self) -> dict[str, object]:
        """인증된 조회 결과만 반환하고 원문 오류는 공개하지 않는다."""
        ...

    async def read_workday(self) -> dict[str, object]:
        """근무 기록·퇴근 예상과 계산 상태만 읽고 수정하지 않는다."""
        ...
