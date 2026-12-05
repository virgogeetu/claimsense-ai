"""The governed door (ADR-007, ADR-014): the only service that reads CMS, PAS and DOCS.

Two transports, one enforcement path (`governed_call`):
- typed HTTP tools:  POST /tools/{tool}
- MCP (streamable HTTP): POST /mcp, tools cms_get_claim, pas_get_policy_for_claim, docs_get_text, clauses_search, ...

Every request except GET /health needs a valid claim-scoped OBO token (refused 401 otherwise). Every tool call is
checked for entitlement in code and audited ALLOW or DENY with user, action and resource.
"""
from __future__ import annotations

import contextlib
import json
import uuid

from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse
from mcp.server.mcpserver import Context, MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.server.transport_security import TransportSecuritySettings

from ..config import Settings, get_settings
from ..contracts.cms import ClaimRecord, GetClaimRequest, ListPriorClaimsRequest, ListPriorClaimsResponse
from ..contracts.docs import DocumentMeta, DocumentText, GetDocumentTextRequest, ListDocumentsRequest, ListDocumentsResponse
from ..contracts.pas import ClauseHit, GetPolicyForClaimRequest, PolicySnapshot, SearchClausesRequest, SearchClausesResponse
from ..db import Database, now_iso, open_database
from ..fixtures import Fixtures, load_fixtures
from ..guardrails import redact_pii, scan_injection
from ..retrieval import ClauseIndex
from ..security import AuthError, OboPrincipal, is_entitled, verify_obo_token

SERVICE = "door"
PUBLIC_ROUTES = {("GET", "/health")}  # liveness only; returns no data
# MCP tool name -> door tool. Underscored names for MCP clients; dotted names on the HTTP transport.
MCP_TOOLS = {"access_check": "access.check", "cms_get_claim": "cms.get_claim",
             "cms_list_prior_claims": "cms.list_prior_claims", "pas_get_policy_for_claim": "pas.get_policy_for_claim",
             "docs_list": "docs.list", "docs_get_text": "docs.get_text", "clauses_search": "clauses.search"}


def _bearer(value: str | None) -> str | None:
    return value.removeprefix("Bearer ").strip() if value and value.startswith("Bearer ") else None


class Denied(Exception):
    def __init__(self, status: int, code: str, reason: str):
        self.status, self.code, self.reason = status, code, reason


def create_door_app(settings: Settings | None = None, db: Database | None = None) -> FastAPI:
    settings = settings or get_settings()
    fx: Fixtures = load_fixtures(settings.data_dir)
    index = ClauseIndex(fx.clauses)
    db = db or open_database(settings)
    mcp = MCPServer(name="claimsense-door", instructions="Governed, audited, claim-scoped access to CMS, PAS and DOCS.")

    @contextlib.asynccontextmanager
    async def lifespan(_app):
        async with mcp.session_manager.run():
            yield

    # No /docs, /redoc or /openapi.json: every route is either guarded or listed in PUBLIC_ROUTES.
    app = FastAPI(title="ClaimSense governed door", version="0.4", lifespan=lifespan,
                  docs_url=None, redoc_url=None, openapi_url=None)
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

    async def governed_call(tool: str, body: dict, token: str | None, request_id: str,
                            transport: str) -> tuple[int, dict]:
        """The one enforcement path for both transports: verify, entitle, run, audit."""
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
                     decision="DENY", reason=e.reason, detail={"transport": transport})
            return e.status, {"error_code": e.code, "message": e.reason, "request_id": request_id}
        except ValueError as e:  # pydantic validation
            db.audit(service=SERVICE, request_id=request_id, user_id=user, action=tool, resource=resource,
                     decision="DENY", reason="VALIDATION_FAILED", detail={"transport": transport})
            return 422, {"error_code": "VALIDATION_FAILED", "message": str(e)[:300], "request_id": request_id}
        db.audit(service=SERVICE, request_id=request_id, user_id=user, action=tool, resource=resource,
                 decision="ALLOW", detail={"transport": transport})
        return 200, result if isinstance(result, dict) else result.model_dump(mode="json")

    # ---- transport-level guard: no valid OBO token, no entry (every route except PUBLIC_ROUTES) -------------
    @app.middleware("http")
    async def require_obo_token(request: Request, call_next):
        request_id = request.headers.get("x-request-id") or str(uuid.uuid4())
        request.state.request_id = request_id
        if (request.method, request.url.path) in PUBLIC_ROUTES:
            return await call_next(request)
        token = _bearer(request.headers.get("authorization"))
        try:
            p = verify_obo_token(settings.obo_secret, token)
        except AuthError as e:
            db.audit(service=SERVICE, request_id=request_id, user_id=None, action=f"http {request.method}",
                     resource=f"route:{request.url.path}", decision="DENY", reason=e.reason)
            return JSONResponse(status_code=401, content={"error_code": e.code, "message": e.reason,
                                                          "request_id": request_id})
        response = await call_next(request)
        if not request.url.path.startswith("/tools/"):  # tool calls are audited by governed_call
            db.audit(service=SERVICE, request_id=request_id, user_id=p.user_id, action=f"http {request.method}",
                     resource=f"route:{request.url.path}", decision="ALLOW" if response.status_code < 400 else "DENY",
                     reason=None if response.status_code < 400 else f"HTTP_{response.status_code}")
        return response

    @app.get("/health")
    async def health():
        return {"status": "ok", "service": SERVICE, "transports": ["http", "mcp"]}

    @app.post("/tools/{tool}")
    async def tool_call(tool: str, request: Request, authorization: str | None = Header(None)):
        try:
            body = await request.json()
        except json.JSONDecodeError:
            body = {}
        status, payload = await governed_call(tool, body if isinstance(body, dict) else {}, _bearer(authorization),
                                              request.state.request_id, "http")
        return JSONResponse(status_code=status, content=payload)

    # ---- MCP transport: the same tools, the same enforcement --------------------------------------------------
    def register(mcp_name: str, door_tool: str, description: str):
        async def call(ctx: Context, claim_number: str = "", document_id: str = "", query: str = "",
                       top_k: int = 5) -> dict:
            args = {"claim_number": claim_number, "document_id": document_id, "query": query, "top_k": top_k}
            needed = {"docs.get_text": ["document_id"], "clauses.search": ["claim_number", "query", "top_k"]}
            body = {k: args[k] for k in needed.get(door_tool, ["claim_number"])}
            headers = {k.lower(): v for k, v in (ctx.headers or {}).items()}
            status, payload = await governed_call(door_tool, body, _bearer(headers.get("authorization")),
                                                  headers.get("x-request-id") or str(uuid.uuid4()), "mcp")
            if status != 200:
                raise ToolError(json.dumps(payload))
            return payload
        mcp.add_tool(call, name=mcp_name, description=description)

    for mcp_name, door_tool in MCP_TOOLS.items():
        register(mcp_name, door_tool, f"Governed {door_tool}: claim-scoped OBO token required; audited.")

    app.mount("/", mcp.streamable_http_app(
        streamable_http_path="/mcp", stateless_http=True, json_response=True,
        transport_security=TransportSecuritySettings(
            allowed_hosts=["localhost", "localhost:*", "127.0.0.1", "127.0.0.1:*", "door", "door:*", "testserver"],
            allowed_origins=["http://localhost", "http://localhost:*", "http://127.0.0.1:*"])))
    return app


def app() -> FastAPI:  # uvicorn --factory entry point
    return create_door_app()
