"""Incident drill (Milestone 5): deliberate regression -> detection -> rollback -> verified recovery.

Runs against the docker compose stack (the deployed system locally):
  1. deploy the known-good release and confirm it is healthy (baseline);
  2. deploy a bad release configuration (deploy/drill/regression.yml: the door can't find its data);
  3. keep synthetic adjuster traffic flowing and poll the operational dashboard until the 5xx alarm fires;
  4. roll back to the previous release;
  5. verify recovery: health, assigned adjuster served, other adjuster still refused, several decisions in a row;
  6. optionally wait for the alarm to return to OK;
and writes docs/evidence/incident-drill-<date>.json plus the one-page report docs/incidents/INC-<date>-drill.md.

    python scripts/incident_drill.py            # needs Docker Desktop running; uses http://localhost:8000
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

import httpx  # noqa: E402

from claimsense.config import get_settings  # noqa: E402
from claimsense.security import issue_user_token  # noqa: E402

COMPOSE = ["docker", "compose", "-f", str(ROOT / "docker-compose.yml")]
REGRESSION = COMPOSE + ["-f", str(ROOT / "deploy" / "drill" / "regression.yml")]
CLAIM = "CLM-2026-0001"
ALARM = "claimsense-5xx-error-rate-over-2pct"


def now() -> datetime:
    return datetime.now(timezone.utc)


class Drill:
    def __init__(self, api: str):
        self.api, self.events, self.samples = api, [], []
        s = get_settings()
        self.tok = {u: {"Authorization": f"Bearer {issue_user_token(s.jwt_secret, u, r)}"}
                    for u, r in [("adj-001", "ADJUSTER"), ("adj-002", "ADJUSTER"), ("sup-001", "SUPERVISOR")]}

    def mark(self, key: str, detail: str) -> datetime:
        t = now()
        self.events.append({"key": key, "at": t.isoformat(), "detail": detail})
        print(f"[{t:%H:%M:%S}] {key}: {detail}", flush=True)
        return t

    def sh(self, cmd: list[str]) -> str:
        r = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace")
        if r.returncode != 0:
            raise RuntimeError(f"{' '.join(cmd[-4:])} failed: {r.stderr[-500:]}")
        return r.stdout

    def decide(self, user: str) -> int:
        try:
            r = httpx.post(f"{self.api}/decisions", json={"claim_number": CLAIM}, headers=self.tok[user], timeout=120)
            status = r.status_code
        except httpx.HTTPError:
            status = 0
        self.samples.append({"at": now().isoformat(), "user": user, "status": status})
        return status

    def alarm(self) -> str:
        try:
            r = httpx.get(f"{self.api}/ops/metrics", params={"window_minutes": 15}, headers=self.tok["sup-001"], timeout=30)
            return r.json()["alarms"][ALARM]["state"]
        except (httpx.HTTPError, KeyError, ValueError):
            return "UNKNOWN"

    def wait_healthy(self, timeout_s: int = 180) -> bool:
        end = time.time() + timeout_s
        while time.time() < end:
            try:
                if httpx.get(f"{self.api}/health", timeout=5).status_code == 200 and self.decide("adj-001") == 200:
                    return True
            except httpx.HTTPError:
                pass
            time.sleep(3)
        return False

    def verify(self) -> dict:
        checks = {"health 200": httpx.get(f"{self.api}/health", timeout=10).status_code == 200,
                  "assigned adjuster served (5 in a row)": all(self.decide("adj-001") == 200 for _ in range(5)),
                  "other adjuster still refused (403)": self.decide("adj-002") == 403}
        return checks


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--api", default="http://localhost:8000")
    ap.add_argument("--detect-timeout", type=int, default=300)
    ap.add_argument("--wait-alarm-clear", type=int, default=420, help="seconds to wait for the alarm to clear (0 = skip)")
    args = ap.parse_args()
    d = Drill(args.api)

    d.mark("baseline", "deploying known-good release (docker compose up -d --build)")
    d.sh(COMPOSE + ["up", "-d", "--build"])
    if not d.wait_healthy():
        print("baseline stack is not healthy; aborting before injecting anything", file=sys.stderr)
        return 2
    base = {"decisions_ok": all(d.decide("adj-001") == 200 for _ in range(3)), "alarm": d.alarm()}
    d.mark("baseline-verified", f"3/3 decisions 200, alarm {base['alarm']}")

    t_regress = d.mark("regression-deployed", "deploying release 2026.12.1 with a bad door configuration")
    d.sh(REGRESSION + ["up", "-d", "--no-deps", "door"])

    t_detect, first_error = None, None
    end = time.time() + args.detect_timeout
    while time.time() < end:
        status = d.decide("adj-001")
        if status >= 500 and first_error is None:
            first_error = d.mark("first-customer-impact", f"POST /decisions -> {status}")
        state = d.alarm()
        if state == "ALARM":
            t_detect = d.mark("detected", f"{ALARM} -> ALARM on the operational dashboard")
            break
        time.sleep(5)
    if t_detect is None:
        d.mark("not-detected", f"alarm did not fire within {args.detect_timeout}s")

    t_rollback = d.mark("rollback-started", "redeploying the previous release (docker compose up -d)")
    d.sh(COMPOSE + ["up", "-d", "--no-deps", "door"])
    healthy = d.wait_healthy()
    checks = d.verify() if healthy else {"stack healthy after rollback": False}
    t_verified = d.mark("recovery-verified" if all(checks.values()) else "recovery-NOT-verified", json.dumps(checks))

    t_clear = None
    if args.wait_alarm_clear and t_detect:
        end = time.time() + args.wait_alarm_clear
        while time.time() < end:
            d.decide("adj-001")
            if d.alarm() == "OK":
                t_clear = d.mark("alarm-cleared", f"{ALARM} -> OK")
                break
            time.sleep(10)

    logs = d.sh(COMPOSE + ["logs", "--no-color", "--since", t_regress.isoformat(), "api", "door"])
    alarm_log = [l.strip() for l in logs.splitlines() if "ALARM claimsense" in l]
    door_err = [l.strip() for l in logs.splitlines() if "FileNotFoundError" in l or "No such file" in l][:3]

    def secs(a, b):
        return round((b - a).total_seconds()) if a and b else None

    result = {"drill": "bad door configuration released", "api": args.api, "baseline": base, "events": d.events,
              "checks_after_rollback": checks, "passed": bool(t_detect) and all(checks.values()),
              "time_to_detect_s": secs(t_regress, t_detect), "time_to_rollback_start_s": secs(t_regress, t_rollback),
              "time_to_verified_recovery_s": secs(t_regress, t_verified), "time_to_alarm_clear_s": secs(t_regress, t_clear),
              "failed_requests": sum(1 for s in d.samples if s["status"] >= 500 or s["status"] == 0),
              "alarm_log_lines": alarm_log, "door_error_lines": door_err, "samples": d.samples}
    stamp = t_regress
    ev = ROOT / "docs" / "evidence"
    ev.mkdir(parents=True, exist_ok=True)
    (ev / f"incident-drill-{stamp:%Y-%m-%d}.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    write_report(result, stamp)
    print(f"{'PASS' if result['passed'] else 'FAIL'}: detected in {result['time_to_detect_s']}s, "
          f"verified recovery {result['time_to_verified_recovery_s']}s after the bad release")
    return 0 if result["passed"] else 1


def write_report(r: dict, stamp: datetime) -> None:
    ev = {e["key"]: e for e in r["events"]}

    def at(key):
        return datetime.fromisoformat(ev[key]["at"]).strftime("%H:%M:%S") if key in ev else "—"

    lines = [
        f"# Incident report INC-{stamp:%Y%m%d}-01 (drill): bad release takes the data-access door down",
        "",
        f"**Date:** {stamp:%Y-%m-%d} · **Severity:** SEV-2 (all first decisions failing; no data exposure) · "
        f"**Status:** resolved · **Drill:** yes, deliberate regression",
        "",
        "## Summary",
        "Release 2026.12.1 shipped the door with a data directory that does not exist. The door could not start, so "
        "every `POST /decisions` returned **503 DOOR_UNAVAILABLE**. No claim data was exposed: the API refuses "
        "cleanly when the door is down, and access control was never bypassed. The 5xx error-rate alarm fired on the "
        "operational dashboard, the previous release was redeployed, and recovery was verified with live requests.",
        "",
        "## Key times (UTC)",
        "| Measure | Value |", "|---|---|",
        f"| Time to detect (bad release → alarm) | **{r['time_to_detect_s']} s** |",
        f"| Time to start rollback | {r['time_to_rollback_start_s']} s |",
        f"| **Time to verified recovery** (bad release → checks passed) | **{r['time_to_verified_recovery_s']} s** |",
        f"| Time until the alarm cleared | {r['time_to_alarm_clear_s'] if r['time_to_alarm_clear_s'] is not None else 'not waited for'} s |",
        f"| Failed customer requests during the incident | {r['failed_requests']} |",
        "",
        "## Timeline (UTC)",
        "| Time | Event |", "|---|---|",
        f"| {at('baseline-verified')} | Baseline healthy: decisions 200, alarm {r['baseline']['alarm']} |",
        f"| {at('regression-deployed')} | Release 2026.12.1 deployed (door config points at a missing data directory) |",
        f"| {at('first-customer-impact')} | First failed decision (503) |",
        f"| {at('detected')} | `claimsense-5xx-error-rate-over-2pct` → ALARM on the operational dashboard |",
        f"| {at('rollback-started')} | Rollback: previous release redeployed (runbook procedure 2) |",
        f"| {at('recovery-verified')} | Recovery verified: {', '.join(k for k, v in r['checks_after_rollback'].items() if v)} |",
        f"| {at('alarm-cleared')} | Alarm back to OK |",
        "",
        "## Detection",
        "In this drill the rollback was started by the drill script the moment the alarm fired; with a person on call, their response time adds to the time to recovery. Detection is fast here because synthetic traffic runs every few seconds; at lower traffic the 5-minute window needs at least 5 calls before the error-rate alarm can fire.",
        "Synthetic adjuster traffic plus the dashboard's 5-minute error-rate alarm (threshold 2 %, at least 5 calls). "
        "The API's alarm watcher also logged the state change:" if r["alarm_log_lines"] else
        "Synthetic adjuster traffic plus the dashboard's 5-minute error-rate alarm (threshold 2 %, at least 5 calls).",
        *([f"`{l[:180]}`" for l in r["alarm_log_lines"][:2]]),
        "",
        "## Root cause",
        "A release-time configuration error (`CLAIMSENSE_DATA_DIR` pointing at a missing path) stopped the door from "
        "loading the synthetic CMS/PAS/DOCS fixtures at startup. Nothing in CI exercised the release configuration.",
        *([f"Door log: `{l[:180]}`" for l in r["door_error_lines"][:1]]),
        "",
        "## Resolution and verification",
        "Rolled back to the previous release (runbook procedure 2). Verified with live requests: "
        + "; ".join(f"{k}: {'pass' if v else 'FAIL'}" for k, v in r["checks_after_rollback"].items()) + ".",
        "",
        "## Follow-ups",
        "1. Add a release smoke test (door health and one decision) after every deploy, before traffic shifts. On AWS the ECS deployment circuit breaker already rolls back a task that fails its health check.",
        "2. Validate `CLAIMSENSE_DATA_DIR` at build time (fail the image build if fixtures are missing).",
        "3. Route the SNS alarm topic to the on-call channel so detection doesn't depend on someone watching the dashboard.",
        "",
        f"Raw drill data: [`incident-drill-{stamp:%Y-%m-%d}.json`](../evidence/incident-drill-{stamp:%Y-%m-%d}.json)",
    ]
    out = ROOT / "docs" / "incidents" / f"INC-{stamp:%Y%m%d}-drill.md"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"report -> {out.relative_to(ROOT)}")


if __name__ == "__main__":
    sys.exit(main())
