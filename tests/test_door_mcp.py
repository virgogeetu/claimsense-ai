"""The MCP transport of the governed door, called by a real MCP client over HTTP."""
import json
import socket
import threading
import time

import httpx
import httpx2
import pytest
import uvicorn
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from claimsense.door.app import MCP_TOOLS, create_door_app
from claimsense.security import Principal, issue_obo_token

pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
def door_url(settings, db):
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(create_door_app(settings, db), host="127.0.0.1", port=port, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    for _ in range(100):
        if server.started:
            break
        time.sleep(0.05)
    yield f"http://127.0.0.1:{port}"
    server.should_exit = True
    thread.join(timeout=5)


async def mcp_call(url: str, token: str | None, tool: str, args: dict):
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    async with httpx2.AsyncClient(headers=headers, timeout=30) as http:
        async with streamable_http_client(f"{url}/mcp", http_client=http) as (read, write, *_):
            async with ClientSession(read, write) as session:
                await session.initialize()
                tools = {t.name for t in (await session.list_tools()).tools}
                return tools, await session.call_tool(tool, args)


def obo(settings, user, role, claim):
    return issue_obo_token(settings.obo_secret, Principal(user, role), claim)


async def test_mcp_refuses_requests_without_a_valid_token(door_url, db):
    r = httpx.post(f"{door_url}/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
                   headers={"Accept": "application/json, text/event-stream"})
    assert r.status_code == 401
    r = httpx.post(f"{door_url}/mcp", json={}, headers={"Authorization": "Bearer forged.token.value"})
    assert r.status_code == 401
    assert sum(a["decision"] == "DENY" and a["resource"] == "route:/mcp" for a in db.audit_rows()) == 2


async def test_mcp_entitled_user_reads_claim_and_is_audited(door_url, settings, db):
    tools, result = await mcp_call(door_url, obo(settings, "adj-001", "ADJUSTER", "CLM-2026-0001"),
                                   "cms_get_claim", {"claim_number": "CLM-2026-0001"})
    assert tools == set(MCP_TOOLS)
    assert not result.is_error
    payload = result.structured_content or json.loads(result.content[0].text)
    payload = payload.get("result", payload)
    assert payload["claim_number"] == "CLM-2026-0001"
    rows = [a for a in db.audit_rows() if a["action"] == "cms.get_claim"]
    assert rows and rows[-1]["decision"] == "ALLOW" and rows[-1]["user_id"] == "adj-001"
    assert json.loads(rows[-1]["detail"])["transport"] == "mcp"


async def test_mcp_other_users_claim_is_refused_and_audited(door_url, settings, db):
    _, result = await mcp_call(door_url, obo(settings, "adj-002", "ADJUSTER", "CLM-2026-0001"),
                               "cms_get_claim", {"claim_number": "CLM-2026-0001"})
    assert result.is_error and "NOT_ENTITLED" in result.content[0].text
    assert "Accord" not in result.content[0].text  # no claim data in the refusal
    rows = [a for a in db.audit_rows() if a["action"] == "cms.get_claim"]
    assert rows[-1]["decision"] == "DENY" and rows[-1]["user_id"] == "adj-002"


async def test_mcp_token_scoped_to_one_claim(door_url, settings):
    _, result = await mcp_call(door_url, obo(settings, "adj-001", "ADJUSTER", "CLM-2026-0001"),
                               "cms_get_claim", {"claim_number": "CLM-2026-0002"})
    assert result.is_error and "OUTSIDE_TOKEN_CLAIM_SCOPE" in result.content[0].text
