"""임시 개발·배포 프로필에서 실제 CLI 발급 수명과 stdio를 검증한다."""

import asyncio
import json
import os
import plistlib
import signal
import socket
import sys
from pathlib import Path

import httpx
import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from tests.fixtures.mcp_lists import ADMIN


@pytest.mark.parametrize("profile", ["development", "release"])
async def test_cli_lifecycle_with_temporary_profiles(tmp_path: Path, profile: str) -> None:
    """두 프로필에서 발급 키로 stdio를 연결하고 폐기 뒤 조회가 거절되는지 확인한다."""
    root, database = tmp_path / profile, tmp_path / "data.sqlite3"
    root.mkdir(mode=0o700)
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
    bootstrap = root / "bootstrap.json"
    bootstrap.write_text(json.dumps({"version": 2, "databasePath": str(database), "port": port}))
    bootstrap.chmod(0o600)
    contents = root / "Catch.app/Contents"
    contents.mkdir(parents=True)
    (contents / "Info.plist").write_bytes(plistlib.dumps({"SUPublicEDKey": "fixture-public-key"}))
    env = {
        "PATH": os.defpath,
        "PYTHONPATH": str(Path.cwd()),
        "FIXTURE_DATABASE": str(database),
        "FIXTURE_PORT": str(port),
        "FIXTURE_PROFILE_ROOT": str(root),
        "FIXTURE_PROFILE": profile,
    }
    app = await asyncio.create_subprocess_exec(
        sys.executable,
        "-m",
        "tests.fixtures.mcp_list_app",
        env=env,
        stdout=asyncio.subprocess.DEVNULL,
        stderr=asyncio.subprocess.DEVNULL,
    )
    try:
        async with httpx.AsyncClient(
            base_url=f"http://127.0.0.1:{port}",
            trust_env=False,
            headers={"Authorization": f"Bearer {ADMIN}"},
        ) as client:
            for _ in range(100):
                assert app.returncode is None
                try:
                    if (await client.get("/v1/status")).status_code == 200:
                        break
                except httpx.HTTPError:
                    pass
                await asyncio.sleep(0.05)
            else:
                raise AssertionError("격리 개발 API 준비 시간 초과")
            issued = await client.post(
                "/v1/mcp/tokens", json={"name": "fixture", "expiresInDays": 1}
            )
            issued.raise_for_status()
            token, identifier = issued.json()["token"], issued.json()["id"]
            assert token not in (await client.get("/v1/mcp/settings")).text
            parameters = StdioServerParameters(
                command=sys.executable,
                args=["-m", "tests.fixtures.mcp_list_cli", "mcp"],
                env={**env, "MCP_ACCESS_TOKEN": token, "LOCAL_API_PORT": str(port)},
            )
            async with stdio_client(parameters) as (read, write):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    result = await session.call_tool("get_my_system_status", {})
                    assert not result.isError
                    assert result.structuredContent is not None
                    assert result.structuredContent["phase"] == "notion_watch"
                    assert (
                        await client.post("/v1/mcp/tokens/" + identifier + "/revoke")
                    ).is_success
                    assert (await session.call_tool("get_my_system_status", {})).isError
    finally:
        app.terminate()
        await asyncio.wait_for(app.wait(), 10)
    assert app.returncode in (0, -signal.SIGTERM)
