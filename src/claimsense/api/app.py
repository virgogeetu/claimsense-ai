"""ClaimSense API. Order of operations on every request (ADR-007):

1. verify the user token (code)        -> 401, audited
2. validate the body (extra fields fail)  -> 422, audited
3. entitlement through the door (code)  -> 403, audited, no claim data, no agent run
4. fetch file, compute facts, run agents, apply guardrails and precedence
"""
from __future__ import annotations

import hashlib
import json
import logging
import uuid
from datetime import datetime, timezone
from pathlib import Path

import httpx
from fastapi import FastAPI, Header, Request
from fastapi.responses import FileResponse, JSONResponse
from pydantic import ValidationError

from ..agentset import AgentRunner, OpenAIAgentRunner
from ..config import Settings, get_settings
from ..contracts.decision import (AdjusterAction, DecisionStatus, FirstDecisionRequest, RecordAdjusterActionRequest,
                                  RecordAdjusterActionResponse)
from ..db import Database
from ..door.client import DoorClient, DoorError
from ..pipeline import decide, fetch_file
from ..security import AuthError, Principal, issue_obo_token, verify_user_token

SERVICE = "api"
log = logging.getLogger("claimsense.api")
_STATIC = Path(__file__).with_name("static")


def _error(status: int, code: str, message: str, request_id: str) -> JSONResponse:
    return JSONResponse(status_code=status, content={"error_code": code, "message": message, "request_id": request_id})


def create_app(settings: Settings | None = None, db: Database | None = None,
               door_http: httpx.AsyncClient | None = None, runner: AgentRunner | None = None) -> FastAPI:
    settings = settings or get_settings()
    db = db or Database(settings.db_path)
    door_http = door_http or httpx.AsyncClient(base_url=settings.door_url, timeout=30)
    app = FastAPI(title="ClaimSense AI", version="0.3")
    app.state.db, app.state.runner = db, runner or OpenAIAgentRunner(settings.model)

    def authenticate(authorization: str | None, request_id: str, action: str, resource: str) -> Principal | JSONResponse:
        try:
            return verify_user_token(settings.jwt_secret, authorization.removeprefix("Bearer ").strip() if authorization else None)
        except AuthError as e:
            db.audit(service=SERVICE, request_id=request_id, user_id=None, action=action, resource=resource,
                     decision="DENY", reason=e.reason)
            return _error(401, e.code, e.reason, request_id)

    async def entitle(p: Principal, claim_number: str, request_id: str, action: str) -> DoorClient | JSONResponse:
        door = DoorClient(door_http, issue_obo_token(settings.obo_secret, p, claim_number), request_id)
        try:
            await door.check_access(claim_number)
        except DoorError as e:
            db.audit(service=SERVICE, request_id=request_id, user_id=p.user_id, action=action,
                     resource=f"claim:{claim_number}", decision="DENY", reason=e.message)
            return _error(e.status, e.error_code, "Not entitled to this claim." if e.status == 403 else e.message, request_id)
        return door

    @app.get("/health")
    async def health():
        return {"status": "ok", "service": SERVICE, "model": app.state.runner.model_name}

    @app.get("/")
    async def ui():
        return FileResponse(_STATIC / "index.html")

    @app.post("/decisions")
    async def create_decision(request: Request, authorization: str | None = Header(None)):
        request_id = str(uuid.uuid4())
        try:
            body = await request.json()
        except json.JSONDecodeError:
            body = {}
        resource = f"claim:{body.get('claim_number', '?')}" if isinstance(body, dict) else "claim:?"
        p = authenticate(authorization, request_id, "decision.create", resource)
        if isinstance(p, JSONResponse):
            return p
        try:
            req = FirstDecisionRequest.model_validate(body)
        except ValidationError as e:
            db.audit(service=SERVICE, request_id=request_id, user_id=p.user_id, action="decision.create",
                     resource=resource, decision="DENY", reason="VALIDATION_FAILED")
            return _error(422, "VALIDATION_FAILED", "; ".join(err["msg"] for err in e.errors())[:300], request_id)
        try:
            door = await entitle(p, req.claim_number, request_id, "decision.create")
            if isinstance(door, JSONResponse):
                return door
            claim_file = await fetch_file(door, req.claim_number)
        except (httpx.HTTPError, DoorError) as e:
            # The door is the only way to the client systems: if it is down, say so; never guess.
            log.error("door unavailable: %s", type(e).__name__)
            db.audit(service=SERVICE, request_id=request_id, user_id=p.user_id, action="decision.create",
                     resource=resource, decision="DENY", reason="DOOR_UNAVAILABLE")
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
        db.audit(service=SERVICE, request_id=request_id, user_id=p.user_id, action="decision.create", resource=resource,
                 decision="ALLOW", detail={"recommendation_id": response["recommendation_id"], "replayed": replayed,
                                           "outcome": response["outcome"], "outcome_origin": response["outcome_origin"]})
        return response

    @app.post("/decisions/{recommendation_id}/action")
    async def record_action(recommendation_id: str, request: Request, authorization: str | None = Header(None),
                            idempotency_key: str | None = Header(None)):
        request_id = str(uuid.uuid4())
        resource = f"recommendation:{recommendation_id}"
        p = authenticate(authorization, request_id, "decision.record_action", resource)
        if isinstance(p, JSONResponse):
            return p
        body = await request.json()
        try:
            req = RecordAdjusterActionRequest.model_validate({**body, "idempotency_key": idempotency_key or body.get("idempotency_key")},
                                                             strict=False)
        except ValidationError as e:
            db.audit(service=SERVICE, request_id=request_id, user_id=p.user_id, action="decision.record_action",
                     resource=resource, decision="DENY", reason="VALIDATION_FAILED")
            return _error(422, "VALIDATION_FAILED", "; ".join(err["msg"] for err in e.errors())[:300], request_id)
        if req.action == AdjusterAction.OVERRIDE and not req.override_reason_code:
            return _error(422, "VALIDATION_FAILED", "override_reason_code is required for OVERRIDE", request_id)
        rec = db.get_recommendation(str(req.recommendation_id))
        if rec is None or str(req.recommendation_id) != recommendation_id:
            return _error(404, "NOT_FOUND", "Recommendation not found", request_id)
        door = await entitle(p, rec["claim_number"], request_id, "decision.record_action")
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
        db.audit(service=SERVICE, request_id=request_id, user_id=p.user_id, action="decision.record_action",
                 resource=resource, decision="ALLOW",
                 detail={"action": req.action.value, "final_outcome": req.final_outcome.value,
                         "override_reason_code": req.override_reason_code,
                         "recommended_outcome": rec["outcome"]})
        return out

    return app


def app() -> FastAPI:  # uvicorn --factory entry point
    return create_app()
