"""Test and eval support. Never used by the running service.

- ScriptedRunner: stands in for the model so tests and the plumbing smoke run work with no API key.
  It reads the expected labels, so its results prove the plumbing, not the model. The eval gate
  refuses to pass with it.
- UnavailableRunner / UngroundedCitationRunner: fault injection for guardrail cases (EVAL-026, 027).
"""
from __future__ import annotations

import json
from pathlib import Path

from .agentset import (AssessmentOutput, ClauseCite, CoverageOutput, DraftOutput, IntakeOutput, RunCtx, SourceRef)


class ScriptedRunner:
    model_name = "scripted-not-a-model"

    def __init__(self, cases_path: Path, clauses_path: Path):
        self.expected: dict[str, dict] = {}
        for line in cases_path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            c = json.loads(line)
            claim = c["inputs"].get("claim_ref") or c["inputs"]["cms"]["claim_number"]
            if c.get("expected_outcome") and "harness" not in c:
                self.expected.setdefault(claim, c)
        self.headings = {c["clause_id"]: c["heading"]
                         for c in map(json.loads, clauses_path.read_text(encoding="utf-8").splitlines()) if c}
        self.calls = 0

    def _case(self, ctx: RunCtx) -> dict:
        self.calls += 1
        return self.expected.get(ctx.claim_number, {"expected_outcome": "FLAG", "expected_citations": []})

    async def intake(self, ctx, prompt):
        c = self._case(ctx)
        return IntakeOutput(summary="scripted", facts=[], contradictions=[], suspicious_document_content=[],
                            missing_documents=["police report"] if "missing-document" in c.get("tags", []) else [])

    async def coverage(self, ctx, prompt):
        c = self._case(ctx)
        cites = []
        for clause_id in c.get("expected_citations", []):
            resp = await ctx.door.search_clauses(ctx.claim_number, self.headings.get(clause_id, clause_id), top_k=4)
            ctx.retrievals[resp.retrieval_id] = {h.clause_id for h in resp.hits}
            if clause_id in ctx.retrievals[resp.retrieval_id]:
                cites.append(ClauseCite(clause_id=clause_id, retrieval_id=resp.retrieval_id))
        verdict = {"DENY": "DOES_NOT_RESPOND", "FLAG": "AMBIGUOUS"}.get(c["expected_outcome"], "RESPONDS")
        return CoverageOutput(verdict=verdict, statement="scripted", citations=cites, open_questions=[],
                              evidence=[SourceRef(kind="computed_fact", ref="facts.loss_within_term", quote=None)])

    async def assessment(self, ctx, prompt):
        c = self._case(ctx)
        siu = c.get("route_to") == "SIU"
        return AssessmentOutput(fraud_level="HIGH" if siu else "NONE", fraud_indicators=[],
                                total_loss_exposure=c.get("route_to") == "TOTAL_LOSS",
                                injury_exposure=c.get("route_to") == "INJURY", statement="scripted", evidence=[])

    async def draft(self, ctx, prompt):
        c = self._case(ctx)
        return DraftOutput(outcome=c["expected_outcome"], route_to=c.get("route_to"), reasoning="scripted",
                           info_requests=c.get("info_requests", []), evidence=[])


class UnavailableRunner:
    """Every model call fails, as if the API were down."""

    def __init__(self):
        self.model_name = "unavailable"

    async def _fail(self, *_):
        raise ConnectionError("model API unavailable (injected fault)")

    intake = coverage = assessment = draft = _fail


class UngroundedCitationRunner:
    """Wraps a runner; Coverage Check's output is rewritten to cite a clause no retrieval returned."""

    def __init__(self, inner, stub_clause: str):
        self.inner, self.stub = inner, stub_clause
        self.model_name = f"{inner.model_name}+fault:ungrounded-citation"

    async def intake(self, ctx, prompt):
        return await self.inner.intake(ctx, prompt)

    async def coverage(self, ctx, prompt):
        out = await self.inner.coverage(ctx, prompt)
        rid = next(iter(ctx.retrievals), "RTV-none")
        return out.model_copy(update={"citations": [ClauseCite(clause_id=self.stub, retrieval_id=rid)]})

    async def assessment(self, ctx, prompt):
        return await self.inner.assessment(ctx, prompt)

    async def draft(self, ctx, prompt):
        return await self.inner.draft(ctx, prompt)
