"""Operational metrics and alarms (Milestone 5, ADR-016).

Computed from the request_metrics table the API writes for every call. The same two alarms, with the same names
and thresholds, exist as CloudWatch alarms on AWS (infra/claimsense_stack.py):

- claimsense-p95-latency-over-120s     p95 of POST /decisions over the last 5 minutes > 120 s
- claimsense-5xx-error-rate-over-2pct  5xx responses / all calls over the last 5 minutes > 2 % (at least 5 calls)
"""
from __future__ import annotations

import math
from datetime import datetime, timedelta, timezone

BUCKET = timedelta(minutes=5)
P95_LATENCY_THRESHOLD_MS = 120_000
ERROR_RATE_THRESHOLD_PCT = 2.0
MIN_CALLS_FOR_ERROR_ALARM = 5
UNMETERED = {("GET", "/health")}  # liveness probes would swamp the call volume


def p95(values: list[int]) -> int | None:
    if not values:
        return None
    ordered = sorted(values)
    return ordered[max(0, math.ceil(0.95 * len(ordered)) - 1)]


def _summary(rows: list[dict]) -> dict:
    calls = len(rows)
    errors = sum(1 for r in rows if r["status"] >= 500)
    decisions = [r["duration_ms"] for r in rows if r["method"] == "POST" and r["route"] == "/decisions" and r["status"] == 200]
    return {"calls": calls, "errors_5xx": errors, "error_rate_pct": round(100 * errors / calls, 2) if calls else 0.0,
            "p95_latency_ms": p95(decisions), "decisions": len(decisions)}


def alarm_states(rows: list[dict], now: datetime) -> dict[str, dict]:
    recent = [r for r in rows if datetime.fromisoformat(r["at"]) >= now - BUCKET]
    s = _summary(recent)
    latency_breach = s["p95_latency_ms"] is not None and s["p95_latency_ms"] > P95_LATENCY_THRESHOLD_MS
    error_breach = s["calls"] >= MIN_CALLS_FOR_ERROR_ALARM and s["error_rate_pct"] > ERROR_RATE_THRESHOLD_PCT
    return {
        "claimsense-p95-latency-over-120s": {"state": "ALARM" if latency_breach else "OK",
                                             "value": s["p95_latency_ms"], "threshold": P95_LATENCY_THRESHOLD_MS},
        "claimsense-5xx-error-rate-over-2pct": {"state": "ALARM" if error_breach else "OK",
                                                "value": s["error_rate_pct"], "threshold": ERROR_RATE_THRESHOLD_PCT,
                                                "calls": s["calls"]},
    }


def compute(rows: list[dict], now: datetime | None = None, window_minutes: int = 60) -> dict:
    now = now or datetime.now(timezone.utc)
    rows = [r for r in rows if (r["method"], r["route"]) not in UNMETERED]
    start = now - timedelta(minutes=window_minutes)
    buckets = []
    t = start
    while t < now:
        in_bucket = [r for r in rows if t <= datetime.fromisoformat(r["at"]) < t + BUCKET]
        buckets.append({"start": t.isoformat(), **_summary(in_bucket)})
        t += BUCKET
    return {"generated_at": now.isoformat(), "window_minutes": window_minutes,
            "totals": _summary([r for r in rows if datetime.fromisoformat(r["at"]) >= start]),
            "buckets": buckets, "alarms": alarm_states(rows, now)}
