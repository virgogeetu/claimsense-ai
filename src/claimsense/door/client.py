"""Typed client for the governed door. The orchestrator and the Coverage Check tool use this;
nothing else talks to the client systems."""
from __future__ import annotations

import httpx

from ..contracts.cms import ClaimRecord, ListPriorClaimsResponse
from ..contracts.docs import DocumentText, ListDocumentsResponse
from ..contracts.pas import PolicySnapshot, SearchClausesResponse


class DoorError(Exception):
    def __init__(self, status: int, error_code: str, message: str):
        super().__init__(f"{status} {error_code}: {message}")
        self.status, self.error_code, self.message = status, error_code, message


class DoorClient:
    def __init__(self, http: httpx.AsyncClient, obo_token: str, request_id: str):
        self.http, self.token, self.request_id = http, obo_token, request_id

    async def _call(self, tool: str, body: dict) -> dict:
        r = await self.http.post(f"/tools/{tool}", json=body,
                                 headers={"Authorization": f"Bearer {self.token}", "X-Request-Id": self.request_id})
        if r.status_code != 200:
            err = r.json()
            raise DoorError(r.status_code, err.get("error_code", "ERROR"), err.get("message", ""))
        return r.json()

    async def check_access(self, claim_number: str) -> None:
        await self._call("access.check", {"claim_number": claim_number})

    async def get_claim(self, claim_number: str) -> ClaimRecord:
        return ClaimRecord.model_validate(await self._call("cms.get_claim", {"claim_number": claim_number}), strict=False)

    async def list_prior_claims(self, claim_number: str) -> ListPriorClaimsResponse:
        return ListPriorClaimsResponse.model_validate(
            await self._call("cms.list_prior_claims", {"claim_number": claim_number}), strict=False)

    async def get_policy(self, claim_number: str) -> PolicySnapshot:
        return PolicySnapshot.model_validate(
            await self._call("pas.get_policy_for_claim", {"claim_number": claim_number}), strict=False)

    async def list_documents(self, claim_number: str) -> ListDocumentsResponse:
        return ListDocumentsResponse.model_validate(await self._call("docs.list", {"claim_number": claim_number}), strict=False)

    async def get_document_text(self, document_id: str) -> DocumentText:
        return DocumentText.model_validate(await self._call("docs.get_text", {"document_id": document_id}), strict=False)

    async def search_clauses(self, claim_number: str, query: str, top_k: int = 5) -> SearchClausesResponse:
        return SearchClausesResponse.model_validate(
            await self._call("clauses.search", {"claim_number": claim_number, "query": query, "top_k": top_k}), strict=False)
