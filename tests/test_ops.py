"""Operational dashboard: metrics from every call, two alarms, supervisor-only access."""
from datetime import datetime, timedelta, timezone

import pytest

from claimsense.ops import compute, p95
from claimsense.testing import ScriptedRunner

pytestmark = pytest.mark.anyio
NOW = datetime(2026, 12, 5, 12, 0, tzinfo=timezone.utc)


@pytest.fixture
def anyio_backend():
    return "asyncio"


def row(minutes_ago: float, status=200, ms=1000, method="POST", route="/decisions"):
    return {"at": (NOW - timedelta(minutes=minutes_ago)).isoformat(), "service": "api", "method": method,
            "route": route, "status": status, "duration_ms": ms}


def test_p95():
    assert p95([]) is None
    assert p95(list(range(1, 101))) == 95


def test_alarms_ok_on_healthy_traffic():
    m = compute([row(1, ms=40_000) for _ in range(20)], NOW)
    assert {a["state"] for a in m["alarms"].values()} == {"OK"}
    assert m["totals"]["calls"] == 20 and m["totals"]["error_rate_pct"] == 0.0


def test_error_rate_alarm_fires_above_2_percent_with_enough_calls():
    rows = [row(1) for _ in range(10)] + [row(1, status=503, route="/decisions") for _ in range(2)]
    assert compute(rows, NOW)["alarms"]["claimsense-5xx-error-rate-over-2pct"]["state"] == "ALARM"
    few = [row(1, status=503) for _ in range(3)]  # fewer than 5 calls: not enough evidence
    assert compute(few, NOW)["alarms"]["claimsense-5xx-error-rate-over-2pct"]["state"] == "OK"


def test_latency_alarm_uses_p95_of_decisions_in_the_last_5_minutes():
    slow = [row(1, ms=150_000) for _ in range(5)] + [row(1, ms=30_000) for _ in range(5)]
    assert compute(slow, NOW)["alarms"]["claimsense-p95-latency-over-120s"]["state"] == "ALARM"
    old_slow = [row(20, ms=150_000) for _ in range(5)]  # outside the 5-minute window
    assert compute(old_slow, NOW)["alarms"]["claimsense-p95-latency-over-120s"]["state"] == "OK"


def test_health_probes_are_not_metered():
    m = compute([row(1, method="GET", route="/health") for _ in range(50)], NOW)
    assert m["totals"]["calls"] == 0


async def test_every_call_is_metered_and_dashboard_is_supervisor_only(make_api, scripted, token, db):
    api = make_api(scripted)
    await api.post("/decisions", json={"claim_number": "CLM-2026-0001"}, headers=token())
    await api.post("/decisions", json={"claim_number": "CLM-2026-0001"}, headers=token("adj-002"))
    await api.post("/decisions", json={"claim_number": "CLM-2026-0001"})
    assert (await api.get("/ops/metrics", headers=token())).status_code == 403
    r = await api.get("/ops/metrics", headers=token("sup-001", "SUPERVISOR"))
    assert r.status_code == 200
    body = r.json()
    assert body["totals"]["calls"] >= 4 and body["totals"]["decisions"] == 1
    assert set(body["alarms"]) == {"claimsense-p95-latency-over-120s", "claimsense-5xx-error-rate-over-2pct"}
    statuses = sorted(m["status"] for m in db.request_metrics("2000-01-01"))
    assert {200, 401, 403} <= set(statuses)
