"""ClaimSense API. Order of operations on every request (ADR-007, ADR-014):

1. route guard (code): every route except PUBLIC_ROUTES needs a valid user token   -> 401, audited
2. validate the body (unknown fields fail)                                          -> 422, audited
3. entitlement through the door (code), before any agent                           -> 403, audited, no claim data
4. fetch file, compute facts, run agents, apply guardrails and precedence

Exactly one API audit row is written per request: the handler's (richer) row when it writes one, otherwise the
route guard's. Every response carries X-Request-Id, which keys the door's audit rows for the same request.
"""
from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json
import logging
import re
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
from fastapi import FastAPI, Header, Request
from fastapi.responses import FileResponse, JSONResponse
from pydantic import ValidationError

from ..agentset import AgentRunner, OpenAIAgentRunner
from ..config import Settings, get_settings
from ..contracts.decision import (AdjusterAction, DecisionStatus, FirstDecisionRequest, RecordAdjusterActionRequest,
                                  RecordAdjusterActionResponse)
from ..db import Database, open_database
from ..door.client import DoorClient, DoorError
from ..ops import alarm_states, compute
from ..pipeline import decide, fetch_file
from ..security import AuthError, Principal, UserTokenVerifier, issue_obo_token

SERVICE = "api"
log = logging.getLogger("claimsense.api")
_STATIC = Path(__file__).with_name("static")
# The only routes reachable without a token. Neither returns claim data: a liveness probe and the static UI
# shell (the user pastes a token into it; every call it makes is guarded).
PUBLIC_ROUTES = {("GET", "/health"), ("GET", "/")}


_UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")


def _route_template(path: str) -> str:
    return _UUID.sub("{id}", path)


def _error(status: int, code: str, message: str, request_id: str) -> JSONResponse:
    return JSONResponse(status_code=status, content={"error_code": code, "message": message, "request_id": request_id})


def create_app(settings: Settings | None = None, db: Database | None = None,
               door_http: httpx.AsyncClient | None = None, runner: AgentRunner | None = None) -> FastAPI:
    settings = settings or get_settings()
    db = db or open_database(settings)
    door_http = door_http or httpx.AsyncClient(base_url=settings.door_url, timeout=30)
    @contextlib.asynccontextmanager
    async def lifespan(_app):
        """Evaluate the two alarms every 30 s and log each state change (CloudWatch does this on AWS)."""
        async def watch():
            states: dict[str, str] = {}
            while True:
                now = datetime.now(timezone.utc)
                for name, a in alarm_states(db.request_metrics((now - timedelta(minutes=5)).isoformat()), now).items():
                    if states.get(name, "OK") != a["state"]:
                        log.warning("ALARM %s %s -> %s (value=%s threshold=%s)", name, states.get(name, "OK"),
                                    a["state"], a["value"], a["threshold"])
                    states[name] = a["state"]
                await asyncio.sleep(30)
        task = asyncio.create_task(watch())
        yield
        task.cancel()

    # No /docs, /redoc or /openapi.json: every route is either guarded or listed in PUBLIC_ROUTES.
    app = FastAPI(title="ClaimSense AI", version="0.5", docs_url=None, redoc_url=None, openapi_url=None,
                  lifespan=lifespan)
    app.state.db, app.state.runner = db, runner or OpenAIAgentRunner(settings.model)
    user_tokens = UserTokenVerifier(settings)  # dev HS256 locally, Cognito RS256 in AWS

    def audit(request: Request, *, action: str, resource: str, decision: str, reason: str | None = None,
              detail: dict | None = None) -> None:
        p = getattr(request.state, "principal", None)
        db.audit(service=SERVICE, request_id=request.state.request_id, user_id=p.user_id if p else None,
                 action=action, resource=resource, decision=decision, reason=reason, detail=detail)
        request.state.audited = True

    # ---- route guard: authentication on every route, one audit row for every call ---------------------------
    @app.middleware("http")
    async def guard(request: Request, call_next):
        started = time.perf_counter()

        def meter(status: int) -> None:  # one metrics row per call, for the operational dashboard
            db.record_request(service=SERVICE, method=request.method, route=_route_template(request.url.path),
                              status=status, duration_ms=int((time.perf_counter() - started) * 1000))

        request.state.request_id = str(uuid.uuid4())
        request.state.audited = False
        request.state.principal = None
        route = f"route:{request.url.path}"
        if (request.method, request.url.path) not in PUBLIC_ROUTES:
            auth = request.headers.get("authorization", "")
            try:
                request.state.principal = user_tokens.verify(
                    auth.removeprefix("Bearer ").strip() if auth.startswith("Bearer ") else None)
            except AuthError as e:
                audit(request, action=f"http {request.method}", resource=route, decision="DENY", reason=e.reason)
                response = _error(401, e.code, e.reason, request.state.request_id)
                response.headers["X-Request-Id"] = request.state.request_id
                meter(401)
                return response
        try:
            response = await call_next(request)
        except Exception:
            meter(500)
            raise
        if not request.state.audited:
            ok = response.status_code < 400
            audit(request, action=f"http {request.method}", resource=route, decision="ALLOW" if ok else "DENY",
                  reason=None if ok else f"HTTP_{response.status_code}")
        response.headers["X-Request-Id"] = request.state.request_id
        meter(response.status_code)
        return response

    async def entitle(request: Request, claim_number: str, action: str) -> DoorClient | JSONResponse:
        """Entitlement in code, through the door, before any agent can run."""
        p: Principal = request.state.principal
        door = DoorClient(door_http, issue_obo_token(settings.obo_secret, p, claim_number), request.state.request_id)
        try:
            await door.check_access(claim_number)
        except DoorError as e:
            audit(request, action=action, resource=f"claim:{claim_number}", decision="DENY", reason=e.message)
            return _error(e.status, e.error_code, "Not entitled to this claim." if e.status == 403 else e.message,
                          request.state.request_id)
        return door

    @app.get("/health")
    async def health():
        return {"status": "ok", "service": SERVICE, "model": app.state.runner.model_name}

    @app.get("/")
    async def ui():
        return FileResponse(_STATIC / "index.html")

    @app.post("/decisions")
    async def create_decision(request: Request):
        request_id = request.state.request_id
        try:
            body = await request.json()
        except json.JSONDecodeError:
            body = {}
        resource = f"claim:{body.get('claim_number', '?')}" if isinstance(body, dict) else "claim:?"
        try:
            req = FirstDecisionRequest.model_validate(body)
        except ValidationError as e:
            audit(request, action="decision.create", resource=resource, decision="DENY", reason="VALIDATION_FAILED")
            return _error(422, "VALIDATION_FAILED", "; ".join(err["msg"] for err in e.errors())[:300], request_id)
        try:
            door = await entitle(request, req.claim_number, "decision.create")
            if isinstance(door, JSONResponse):
                return door
            claim_file = await fetch_file(door, req.claim_number)
        except (httpx.HTTPError, DoorError) as e:
            # The door is the only way to the client systems: if it is down, say so; never guess.
            log.error("door unavailable: %s", type(e).__name__)
            audit(request, action="decision.create", resource=resource, decision="DENY", reason="DOOR_UNAVAILABLE")
            return _error(503, "DOOR_UNAVAILABLE", "The data-access service is unavailable; try again shortly.", request_id)

        key = claim_file.cache_key(app.state.runner.model_name)
        response = db.get_recommendation_by_key(key)
        if response and response.get("outcome_origin") == "fallback":
            response = None  # a fallback is never replayed: retry the model once it is back
        replayed = response is not None
        if not replayed:
            result = await decide(claim_file, door, app.state.runner)
            # Fallback results are stored (adjusters can act on them) under a one-off key so they are never reused.
            store_key = key if result.outcome_origin != "fallback" else f"fallback:{result.recommendation_id}"
            response = db.save_recommendation(store_key, result.model_dump(mode="json"))
        audit(request, action="decision.create", resource=resource, decision="ALLOW",
              detail={"recommendation_id": response["recommendation_id"], "replayed": replayed,
                      "outcome": response["outcome"], "outcome_origin": response["outcome_origin"]})
        return response

    @app.get("/decisions/{recommendation_id}")
    async def get_decision(recommendation_id: str, request: Request):
        rec = db.get_recommendation(recommendation_id)
        if rec is None:
            return _error(404, "NOT_FOUND", "Recommendation not found", request.state.request_id)
        door = await entitle(request, rec["claim_number"], "decision.read")
        if isinstance(door, JSONResponse):
            return door
        audit(request, action="decision.read", resource=f"recommendation:{recommendation_id}", decision="ALLOW",
              detail={"claim_number": rec["claim_number"]})
        return rec

    @app.get("/audit")
    async def export_audit(request: Request, request_id: str | None = None, user_id: str | None = None,
                           resource: str | None = None, limit: int = 200):
        """Audit export, supervisors only (role check in code)."""
        p: Principal = request.state.principal
        if p.role != "SUPERVISOR":
            audit(request, action="audit.export", resource="audit", decision="DENY", reason="ROLE_REQUIRED:SUPERVISOR")
            return _error(403, "FORBIDDEN", "Supervisor role required", request.state.request_id)
        rows = [r for r in db.audit_rows(request_id)
                if (not user_id or r["user_id"] == user_id) and (not resource or r["resource"] == resource)]
        audit(request, action="audit.export", resource="audit", decision="ALLOW",
              detail={"filters": {"request_id": request_id, "user_id": user_id, "resource": resource}, "rows": len(rows)})
        return {"count": len(rows[-limit:]), "rows": rows[-limit:]}

    @app.get("/ops/metrics")
    async def ops_metrics(request: Request, window_minutes: int = 60):
        """Operational dashboard data, supervisors only: call volume, 5xx error rate, p95 latency, alarm states."""
        p: Principal = request.state.principal
        if p.role != "SUPERVISOR":
            audit(request, action="ops.metrics", resource="ops", decision="DENY", reason="ROLE_REQUIRED:SUPERVISOR")
            return _error(403, "FORBIDDEN", "Supervisor role required", request.state.request_id)
        window_minutes = max(5, min(window_minutes, 24 * 60))
        now = datetime.now(timezone.utc)
        data = compute(db.request_metrics((now - timedelta(minutes=window_minutes)).isoformat()), now, window_minutes)
        audit(request, action="ops.metrics", resource="ops", decision="ALLOW")
        return data

    @app.post("/decisions/{recommendation_id}/action")
    async def record_action(recommendation_id: str, request: Request, idempotency_key: str | None = Header(None)):
        request_id = request.state.request_id
        resource = f"recommendation:{recommendation_id}"
        p: Principal = request.state.principal
        body = await request.json()
        try:
            req = RecordAdjusterActionRequest.model_validate({**body, "idempotency_key": idempotency_key or body.get("idempotency_key")},
                                                             strict=False)
        except ValidationError as e:
            audit(request, action="decision.record_action", resource=resource, decision="DENY", reason="VALIDATION_FAILED")
            return _error(422, "VALIDATION_FAILED", "; ".join(err["msg"] for err in e.errors())[:300], request_id)
        if req.action == AdjusterAction.OVERRIDE and not req.override_reason_code:
            return _error(422, "VALIDATION_FAILED", "override_reason_code is required for OVERRIDE", request_id)
        if (req.final_outcome.value == "ROUTE") != (req.final_route_to is not None):
            return _error(422, "VALIDATION_FAILED", "final_route_to is required for ROUTE and only for ROUTE", request_id)
        rec = db.get_recommendation(str(req.recommendation_id))
        if rec is None or str(req.recommendation_id) != recommendation_id:
            return _error(404, "NOT_FOUND", "Recommendation not found", request_id)
        door = await entitle(request, rec["claim_number"], "decision.record_action")
        if isinstance(door, JSONResponse):
            return door

        request_hash = hashlib.sha256(req.model_dump_json(exclude={"idempotency_key"}).encode()).hexdigest()
        prior = db.get_action(idempotency_key=str(req.idempotency_key))
        if prior:
            if prior["request_hash"] != request_hash:
                return _error(409, "IDEMPOTENCY_CONFLICT", "Same Idempotency-Key, different payload", request_id)
            return {**prior["response"], "replayed": True}
        if db.get_action(recommendation_id=recommendation_id):
            return _error(409, "ALREADY_ACTIONED", "This recommendation already has a terminal action", request_id)

        status = DecisionStatus.CONFIRMED if req.action == AdjusterAction.CONFIRM else DecisionStatus.OVERRIDDEN
        resp = RecordAdjusterActionResponse(recommendation_id=req.recommendation_id, decision_status=status,
                                            recorded_by=p.user_id, recorded_at=datetime.now(timezone.utc), replayed=False)
        out = resp.model_dump(mode="json")
        db.save_action(recommendation_id, str(req.idempotency_key), request_hash, out)
        audit(request, action="decision.record_action", resource=resource, decision="ALLOW",
              detail={"action": req.action.value, "final_outcome": req.final_outcome.value,
                      "override_reason_code": req.override_reason_code, "recommended_outcome": rec["outcome"]})
        return out

    return app


def app() -> FastAPI:  # uvicorn --factory entry point
    return create_app()
