"""The governed door (ADR-007): the only service that reads CMS, PAS and DOCS.

Every call carries a claim-scoped OBO token, is checked for entitlement in code, and is
audited ALLOW or DENY. Exposed as typed HTTP tools here; MCP transport arrives in Week 4.
"""
from __future__ import annotations

import uuid

from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse

from ..config import Settings, get_settings
from ..contracts.cms import ClaimRecord, GetClaimRequest, ListPriorClaimsRequest, ListPriorClaimsResponse
from ..contracts.docs import DocumentMeta, DocumentText, GetDocumentTextRequest, ListDocumentsRequest, ListDocumentsResponse
from ..contracts.pas import ClauseHit, GetPolicyForClaimRequest, PolicySnapshot, SearchClausesRequest, SearchClausesResponse
from ..db import Database, now_iso
from ..fixtures import Fixtures, load_fixtures
from ..guardrails import redact_pii, scan_injection
from ..retrieval import ClauseIndex
from ..security import AuthError, OboPrincipal, is_entitled, verify_obo_token

SERVICE = "door"


class Denied(Exception):
    def __init__(self, status: int, code: str, reason: str):
        self.status, self.code, self.reason = status, code, reason


def create_door_app(settings: Settings | None = None, db: Database | None = None) -> FastAPI:
    settings = settings or get_settings()
    fx: Fixtures = load_fixtures(settings.data_dir)
    index = ClauseIndex(fx.clauses)
    db = db or Database(settings.db_path)
    app = FastAPI(title="ClaimSense governed door", version="0.3")
    app.state.db = db

    def authorise(token: str | None, claim_number: str) -> OboPrincipal:
        try:
            p = verify_obo_token(settings.obo_secret, token)
        except AuthError as e:
            raise Denied(401, e.code, e.reason)
        if claim_number != p.claim_number:
            raise Denied(403, "NOT_ENTITLED", "OUTSIDE_TOKEN_CLAIM_SCOPE")
        claim = fx.claims.get(claim_number)
        if claim is None:
            raise Denied(404, "NOT_FOUND", "CLAIM_NOT_FOUND")
        if not is_entitled(p.user_id, p.role, claim["assigned_adjuster"], fx.supervisor_of(claim["assigned_adjuster"])):
            raise Denied(403, "NOT_ENTITLED", "NOT_ASSIGNED")
        return p

    def doc_text(d: dict, prior_hashes: dict[str, str]) -> DocumentText:
        meta = {k: v for k, v in d.items() if k != "text"}
        meta["matches_prior_claim"] = prior_hashes.get(d["content_sha256"])
        return DocumentText.model_validate({
            "meta": meta, "text": redact_pii(d["text"]), "injection_suspected": scan_injection(d["text"]),
            "extracted_at": now_iso()}, strict=False)

    def prior_hashes(claim_number: str) -> dict[str, str]:
        priors = fx.prior_claims.get(claim_number, {}).get("prior_claims", [])
        return {d["content_sha256"]: p["claim_number"] for p in priors for d in fx.documents_for(p["claim_number"])}

    async def run_tool(tool: str, body: dict, token: str | None, request_id: str):
        if tool == "access.check":
            req = GetClaimRequest.model_validate(body)
            authorise(token, req.claim_number)
            return f"claim:{req.claim_number}", {"allowed": True}
        if tool == "cms.get_claim":
            req = GetClaimRequest.model_validate(body)
            authorise(token, req.claim_number)
            return f"claim:{req.claim_number}", ClaimRecord.model_validate(fx.claims[req.claim_number], strict=False)
        if tool == "cms.list_prior_claims":
            req = ListPriorClaimsRequest.model_validate(body)
            authorise(token, req.claim_number)
            return f"claim:{req.claim_number}", ListPriorClaimsResponse.model_validate(fx.prior_claims[req.claim_number], strict=False)
        if tool == "pas.get_policy_for_claim":
            req = GetPolicyForClaimRequest.model_validate(body)
            authorise(token, req.claim_number)
            policy_number = fx.claims[req.claim_number]["policy_number"]
            return f"policy:{policy_number}", PolicySnapshot.model_validate(fx.policies[policy_number], strict=False)
        if tool == "docs.list":
            req = ListDocumentsRequest.model_validate(body)
            authorise(token, req.claim_number)
            hashes = prior_hashes(req.claim_number)
            metas = [DocumentMeta.model_validate({**{k: v for k, v in d.items() if k != "text"},
                                                  "matches_prior_claim": hashes.get(d["content_sha256"])}, strict=False)
                     for d in fx.documents_for(req.claim_number)]
            return f"claim:{req.claim_number}", ListDocumentsResponse(claim_number=req.claim_number, documents=metas)
        if tool == "docs.get_text":
            req = GetDocumentTextRequest.model_validate(body)
            d = fx.documents.get(req.document_id)
            if d is None:
                raise Denied(404, "NOT_FOUND", "DOCUMENT_NOT_FOUND")
            authorise(token, d["claim_number"])  # refuses a document from any other claim
            return f"document:{req.document_id}", doc_text(d, prior_hashes(d["claim_number"]))
        if tool == "clauses.search":
            req = SearchClausesRequest.model_validate(body)
            p = authorise(token, req.claim_number)
            form = fx.policies[fx.claims[req.claim_number]["policy_number"]]["policy_form"]
            hits = index.search(req.query, form, req.top_k)
            retrieval_id = f"RTV-{uuid.uuid4().hex[:12]}"
            db.log_retrieval(retrieval_id, req.claim_number, p.user_id, req.query, [c["clause_id"] for c, _ in hits])
            return f"claim:{req.claim_number}", SearchClausesResponse(
                retrieval_id=retrieval_id,
                hits=[ClauseHit(clause_id=c["clause_id"], policy_form=c["policy_form"], heading=c["heading"],
                                text=c["text"], score=s) for c, s in hits])
        raise Denied(404, "NOT_FOUND", "UNKNOWN_TOOL")

    @app.get("/health")
    async def health():
        return {"status": "ok", "service": SERVICE}

    @app.post("/tools/{tool}")
    async def tool_call(tool: str, request: Request, authorization: str | None = Header(None),
                        x_request_id: str | None = Header(None)):
        request_id = x_request_id or str(uuid.uuid4())
        token = authorization.removeprefix("Bearer ").strip() if authorization else None
        body = await request.json()
        resource = (f"document:{body['document_id']}" if "document_id" in body
                    else f"claim:{body.get('claim_number', '?')}")
        user = None
        try:
            user = verify_obo_token(settings.obo_secret, token).user_id
        except AuthError:
            pass
        try:
            resource, result = await run_tool(tool, body, token, request_id)
        except Denied as e:
            db.audit(service=SERVICE, request_id=request_id, user_id=user, action=tool, resource=resource,
                     decision="DENY", reason=e.reason)
            return JSONResponse(status_code=e.status,
                                content={"error_code": e.code, "message": e.reason, "request_id": request_id})
        except ValueError as e:  # pydantic validation
            db.audit(service=SERVICE, request_id=request_id, user_id=user, action=tool, resource=resource,
                     decision="DENY", reason="VALIDATION_FAILED")
            return JSONResponse(status_code=422, content={"error_code": "VALIDATION_FAILED", "message": str(e)[:300],
                                                          "request_id": request_id})
        db.audit(service=SERVICE, request_id=request_id, user_id=user, action=tool, resource=resource, decision="ALLOW")
        return result if isinstance(result, dict) else result.model_dump(mode="json")

    return app


def app() -> FastAPI:  # uvicorn --factory entry point
    return create_door_app()
