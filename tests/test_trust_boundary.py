"""Milestone 4: authorisation on every route, access control before any agent, an audit row for every call."""
import pytest
from fastapi.routing import APIRoute

from claimsense.api.app import PUBLIC_ROUTES as API_PUBLIC
from claimsense.api.app import create_app
from claimsense.door.app import PUBLIC_ROUTES as DOOR_PUBLIC
from claimsense.door.app import create_door_app

pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend():
    return "asyncio"


def routes(app):
    """Every (method, path) the app serves, with path parameters filled in, plus the mounted MCP endpoint."""
    out = []
    for r in app.routes:
        if isinstance(r, APIRoute):
            path = r.path.replace("{recommendation_id}", "00000000-0000-0000-0000-000000000000").replace("{tool}", "cms.get_claim")
            out += [(m, path, r.path) for m in r.methods]
    return out


BAD_TOKENS = [None, "Bearer not-a-jwt", "Bearer eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiJhZGotMDAxIn0.forged", "Basic YWRqOnB3"]


async def test_every_api_route_refuses_requests_without_a_valid_token(make_api, scripted):
    api = make_api(scripted)
    protected = [(m, p, t) for m, p, t in routes(api._transport.app) if (m, t) not in API_PUBLIC]
    assert {t for _, _, t in protected} >= {"/decisions", "/decisions/{recommendation_id}",
                                          "/decisions/{recommendation_id}/action", "/audit"}
    for method, path, _ in protected + [("GET", "/no-such-route", None), ("GET", "/docs", None), ("GET", "/openapi.json", None)]:
        for bad in BAD_TOKENS:
            r = await api.request(method, path, json={"claim_number": "CLM-2026-0001"},
                                  headers={"Authorization": bad} if bad else {})
            assert r.status_code == 401, (method, path, bad, r.status_code)
            assert set(r.json()) == {"error_code", "message", "request_id"}
    assert scripted.calls == 0


async def test_public_routes_are_exactly_health_and_ui_shell(make_api, scripted):
    assert API_PUBLIC == {("GET", "/health"), ("GET", "/")}
    assert DOOR_PUBLIC == {("GET", "/health")}
    import re
    api = make_api(scripted)
    for path in ("/", "/health"):
        assert not re.search(r"CLM-\d{4}-\d{4}", (await api.get(path)).text), path


async def test_every_door_route_refuses_requests_without_a_valid_obo_token(door_http, settings, token):
    door_app = door_http._transport.app
    protected = [(m, p, t) for m, p, t in routes(door_app) if (m, t) not in DOOR_PUBLIC]
    user_token = token()["Authorization"]  # a valid *user* token is not an OBO token: wrong audience
    for method, path, _ in protected + [("POST", "/mcp", None), ("GET", "/anything", None)]:
        for bad in BAD_TOKENS + [user_token]:
            r = await door_http.request(method, path, json={"claim_number": "CLM-2026-0001"},
                                        headers={"Authorization": bad} if bad else {})
            assert r.status_code == 401, (method, path, bad, r.status_code)


async def test_access_control_runs_before_any_agent_and_before_any_data_read(make_api, scripted, token, db):
    r = await make_api(scripted).post("/decisions", json={"claim_number": "CLM-2026-0001"}, headers=token("adj-002"))
    assert r.status_code == 403 and scripted.calls == 0
    rid = r.headers["X-Request-Id"]
    rows = db.audit_rows(rid)
    door_actions = [a["action"] for a in rows if a["service"] == "door"]
    assert door_actions == ["access.check"]  # refused at the entitlement check; no cms/pas/docs read happened
    assert [a["decision"] for a in rows] == ["DENY", "DENY"]


async def test_every_call_writes_exactly_one_api_audit_row(make_api, scripted, token, db):
    api = make_api(scripted)
    calls = [
        ("GET", "/health", None, {}), ("GET", "/", None, {}),
        ("POST", "/decisions", {"claim_number": "CLM-2026-0001"}, token()),
        ("POST", "/decisions", {"claim_number": "CLM-2026-0001"}, token("adj-002")),
        ("POST", "/decisions", {"claim_number": "CLM-2026-0001"}, {}),
        ("GET", "/audit", None, token()),
        ("GET", "/audit", None, token("sup-001", "SUPERVISOR")),
        ("GET", "/decisions/00000000-0000-0000-0000-000000000000", None, token()),
    ]
    ids = []
    for method, path, body, headers in calls:
        r = await api.request(method, path, json=body, headers=headers)
        ids.append(r.headers["X-Request-Id"])
    assert len(set(ids)) == len(calls)
    api_rows = [a for a in db.audit_rows() if a["service"] == "api"]
    assert sorted(a["request_id"] for a in api_rows) == sorted(ids)
    for a in api_rows:
        assert a["action"] and a["resource"] and a["decision"] in ("ALLOW", "DENY")
    by_id = {a["request_id"]: a for a in api_rows}
    assert by_id[ids[3]]["decision"] == "DENY" and by_id[ids[3]]["user_id"] == "adj-002"
    assert by_id[ids[4]]["reason"] == "TOKEN_MISSING" and by_id[ids[4]]["user_id"] is None
    assert by_id[ids[5]]["reason"] == "ROLE_REQUIRED:SUPERVISOR"


async def test_audit_export_is_supervisor_only(make_api, scripted, token):
    api = make_api(scripted)
    assert (await api.get("/audit", headers=token())).status_code == 403
    r = await api.get("/audit", headers=token("sup-001", "SUPERVISOR"))
    assert r.status_code == 200 and "rows" in r.json()
