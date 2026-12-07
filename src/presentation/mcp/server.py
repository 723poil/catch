"""MCP 프로토콜과 조회 포트를 연결한다."""

from mcp.server.fastmcp import FastMCP
from mcp.server.fastmcp.exceptions import ToolError
from mcp.types import ToolAnnotations

from src.application.errors import StatusReadError
from src.application.ports import McpQueryReader


def create_server(reader: McpQueryReader) -> FastMCP:
    """stdio와 상주 HTTP에 같은 조회 도구와 입력 계약을 제공한다."""
    read_only = ToolAnnotations(
        readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False
    )

    server = FastMCP(
        "maeng-mate",
        host="127.0.0.1",
        stateless_http=True,
        json_response=True,
        streamable_http_path="/",
        log_level="WARNING",
    )

    @server.tool(annotations=read_only)
    async def get_my_system_status() -> dict[str, object]:
        """상주 앱의 구현·설정 상태를 읽는다. 수집과 알림은 시작하지 않는다."""
        try:
            return await reader.read_status()
        except StatusReadError:
            raise ToolError("로컬 업무 앱 조회에 실패했습니다.") from None

    @server.tool(annotations=read_only)
    async def get_my_workday() -> dict[str, object]:
        """서울의 오늘 출근·휴가·퇴근 예정을 읽는다. recorded=false는 미기록이며 attendanceTime이 null이면 출근을 추정하지 않는다. actualDepartureAt은 저장한 실제 퇴근이고 expectedDepartureAt은 예상 시각이다. calculationState·workRulesConfigured·warnings를 함께 확인한다. weekend_manual과 non_workday는 출퇴근을 직접 입력할 수 있는 휴무일이며 예정시간과 자동 퇴근 알림은 계산하지 않는다. overtime은 추가근무 수동 체크이며 extraWorkLabel로 야근·주말근무를 구분한다. 저장·수집·알림은 시작하지 않는다."""
        try:
            return await reader.read_workday()
        except StatusReadError:
            raise ToolError(
                "오늘 근무 조회에 실패했습니다. 로컬 앱 연결과 DB 상태를 확인하세요."
            ) from None

    return server
