"""개인 MCP가 근무와 상태를 읽고 저장소 오류를 안전하게 전달하는지 검증한다."""

import pytest
from mcp.server.fastmcp.exceptions import ToolError

from src.application.errors import StatusReadError
from src.presentation.mcp.server import create_server


class Reader:
    """실계정 없이 상태 조회 성공과 근무 조회 실패를 재현한다."""

    async def read_status(self) -> dict[str, object]:
        """상주 앱의 가상 상태를 반환한다."""
        return {"runtime": "python"}

    async def read_workday(self) -> dict[str, object]:
        """저장 오류 원문을 포함한 내부 예외를 일으킨다."""
        raise StatusReadError("private-error")


async def test_personal_tools_safe_errors() -> None:
    """실제 SDK 호출의 응답과 오류에서 내부 원문이 노출되지 않는지 확인한다."""
    server = create_server(Reader())
    assert "python" in str(await server.call_tool("get_my_system_status", {}))
    with pytest.raises(ToolError, match="오늘 근무 조회에 실패") as error:
        await server.call_tool("get_my_workday", {})
    assert "private-error" not in str(error.value)
