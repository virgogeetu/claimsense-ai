"""Two-user access test (Milestone 4) against a running stack, recorded as evidence.

Same claim, two users: the assigned adjuster (adj-001) is served; another adjuster (adj-002) is refused with no
claim data and no agent run. Also records a request with no token, the same pair over the door's MCP endpoint,
and the audit rows for every request (pulled through the supervisor-only GET /audit).

    python scripts/two_user_test.py --api http://localhost:8000 --door http://localhost:8001

Writes docs/evidence/two-user-test-<date>.json and .md. Tokens are dev tokens for synthetic users and are
redacted in the record.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

import httpx  # noqa: E402
import httpx2  # noqa: E402
from mcp import ClientSession  # noqa: E402
from mcp.client.streamable_http import streamable_http_client  # noqa: E402

from claimsense.config import get_settings  # noqa: E402
from claimsense.security import Principal, issue_obo_token, issue_user_token  # noqa: E402

CLAIM = "CLM-2026-0001"
USERS = [("adj-001", "ADJUSTER", "assigned adjuster"), ("adj-002", "ADJUSTER", "different adjuster, same claim")]


def redact(headers: dict, who: str) -> dict:
    return {k: (f"Bearer <token for {who}, redacted>" if k.lower() == "authorization" else v) for k, v in headers.items()}


def user_token(who: str, role: str) -> str:
    """A Cognito access token from CLAIMSENSE_TOKEN_<USER> (e.g. CLAIMSENSE_TOKEN_ADJ_001) when set, for a stack
    on AWS; otherwise a local dev token."""
    env = os.getenv(f"CLAIMSENSE_TOKEN_{who.upper().replace('-', '_')}")
    return env.strip() if env else issue_user_token(get_settings().jwt_secret, who, role)


def call_api(api: str, who: str | None, role: str | None, label: str) -> dict:
    headers = {"Content-Type": "application/json"}
    if who:
        headers["Authorization"] = f"Bearer {user_token(who, role)}"
    body = {"claim_number": CLAIM}
    r = httpx.post(f"{api}/decisions", json=body, headers=headers, timeout=600)
    return {"label": label, "user": who or "(no token)",
            "request": {"method": "POST", "url": f"{api}/decisions", "headers": redact(headers, who or "-"), "body": body},
            "response": {"status": r.status_code, "x_request_id": r.headers.get("x-request-id"), "body": r.json()}}


async def call_mcp(door: str, who: str, role: str) -> dict:
    s = get_settings()
    token = issue_obo_token(s.obo_secret, Principal(who, role), CLAIM)
    args = {"claim_number": CLAIM}
    async with httpx2.AsyncClient(headers={"Authorization": f"Bearer {token}"}, timeout=60) as http:
        async with streamable_http_client(f"{door}/mcp", http_client=http) as (read, write, *_):
            async with ClientSession(read, write) as session:
                await session.initialize()
                tools = [t.name for t in (await session.list_tools()).tools]
                result = await session.call_tool("cms_get_claim", args)
    text = result.content[0].text if result.content else ""
    return {"label": f"MCP cms_get_claim as {who}", "user": who,
            "request": {"transport": "MCP streamable HTTP", "url": f"{door}/mcp", "tool": "cms_get_claim", "arguments": args,
                        "headers": redact({"Authorization": "x"}, f"{who} (OBO, scoped to {CLAIM})")},
            "response": {"is_error": result.is_error, "tools_listed": tools,
                         "content": json.loads(text) if text.startswith("{") else text}}


def audit_for(api: str, request_ids: list[str]) -> list[dict]:
    headers = {"Authorization": f"Bearer {user_token('sup-001', 'SUPERVISOR')}"}
    rows = []
    for rid in request_ids:
        r = httpx.get(f"{api}/audit", params={"request_id": rid}, headers=headers, timeout=30)
        rows += r.json().get("rows", [])
    return rows


def summarise(body) -> str:
    if not isinstance(body, dict):
        return str(body)[:120]
    if "error_code" in body:
        return f"{body['error_code']}: {body.get('message')}"
    if "outcome" in body:
        return (f"{body['outcome']}{'/' + body['route_to'] if body.get('route_to') else ''} "
                f"(origin {body['outcome_origin']}, {body['decision_status']}, claim {body['claim_number']})")
    if "claim_number" in body:
        return f"claim record {body['claim_number']} returned"
    return json.dumps(body)[:120]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--api", default="http://localhost:8000")
    ap.add_argument("--door", default="http://localhost:8001",
                    help="door URL for the MCP checks, or 'none' when it isn't reachable (on AWS the door has no public route)")
    args = ap.parse_args()

    records = [call_api(args.api, u, r, f"{u}: {why}") for u, r, why in USERS]
    records.append(call_api(args.api, None, None, "no token"))
    mcp = [] if args.door == "none" else [asyncio.run(call_mcp(args.door, u, r)) for u, r, _ in USERS]
    rows = audit_for(args.api, [x["response"]["x_request_id"] for x in records])

    a, b, c = records
    checks = {
        "assigned adjuster served (200)": a["response"]["status"] == 200 and a["response"]["body"].get("claim_number") == CLAIM,
        "other adjuster refused (403)": b["response"]["status"] == 403,
        "refusal carries no claim data": set(b["response"]["body"]) == {"error_code", "message", "request_id"},
        "no token refused (401)": c["response"]["status"] == 401,
        "refused request stopped at the entitlement check (no CMS/PAS/DOCS read, no agent)":
            [r["action"] for r in rows if r["request_id"] == b["response"]["x_request_id"] and r["service"] == "door"] == ["access.check"],
        "every request has audit rows with user, action, resource":
            all(any(r["request_id"] == x["response"]["x_request_id"] for r in rows) for x in records)
            and all(r["action"] and r["resource"] and r["decision"] for r in rows),
    }
    if mcp:
        checks["MCP: assigned adjuster served"] = not mcp[0]["response"]["is_error"]
        checks["MCP: other adjuster refused"] = (mcp[1]["response"]["is_error"]
                                                and "NOT_ENTITLED" in json.dumps(mcp[1]["response"]["content"]))
    stamp = datetime.now(timezone.utc)
    out = {"recorded_at": stamp.isoformat(), "api": args.api, "door": args.door, "claim": CLAIM,
           "checks": checks, "passed": all(checks.values()), "requests": records, "mcp_requests": mcp, "audit_rows": rows}
    ev = ROOT / "docs" / "evidence"
    ev.mkdir(parents=True, exist_ok=True)
    base = ev / f"two-user-test-{stamp:%Y-%m-%d}"
    base.with_suffix(".json").write_text(json.dumps(out, indent=2) + "\n", encoding="utf-8")

    md = [f"# Two-user access test — {stamp:%Y-%m-%d %H:%M} UTC", "",
          f"Stack: API `{args.api}`, door `{args.door}`. Same claim **{CLAIM}** (assigned to `adj-001`). "
          f"Result: **{'PASS' if out['passed'] else 'FAIL'}**. Full requests, responses and audit rows: "
          f"[`{base.name}.json`]({base.name}.json).", "", "| Check | Result |", "|---|---|"]
    md += [f"| {k} | {'✅' if v else '❌'} |" for k, v in checks.items()]
    md += ["", "## Requests and responses (HTTP API)", "", "| # | Who | Request | Status | X-Request-Id | Response |", "|---|---|---|---|---|---|"]
    md += [f"| {i} | {x['user']} | `POST /decisions {{\"claim_number\": \"{CLAIM}\"}}` | {x['response']['status']} | "
           f"`{x['response']['x_request_id']}` | {summarise(x['response']['body'])} |" for i, x in enumerate(records, 1)]
    md += ["", "## Requests and responses (door, MCP)", "", "| Who | Tool | Result |", "|---|---|---|"]
    md += [f"| {x['user']} | `cms_get_claim {{\"claim_number\": \"{CLAIM}\"}}` | "
           f"{'refused: ' + json.dumps(x['response']['content'])[:110] if x['response']['is_error'] else summarise(x['response']['content'])} |"
           for x in mcp]
    md += ["", "## Audit rows for the HTTP requests", "", "| Request | Service | User | Action | Resource | Decision | Reason |",
           "|---|---|---|---|---|---|---|"]
    label = {x["response"]["x_request_id"]: x["user"] for x in records}
    md += [f"| {label.get(r['request_id'], '?')} `{r['request_id'][:8]}` | {r['service']} | {r['user_id'] or '—'} | {r['action']} | "
           f"{r['resource']} | {r['decision']} | {r['reason'] or ''} |" for r in rows]
    base.with_suffix(".md").write_text("\n".join(md) + "\n", encoding="utf-8")
    print(f"{'PASS' if out['passed'] else 'FAIL'} -> {base.relative_to(ROOT)}.md")
    for k, v in checks.items():
        print(f"  {'ok ' if v else 'XX '} {k}")
    return 0 if out["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
