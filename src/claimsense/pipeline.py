"""Orchestrator (code): fetch the file through the door, compute facts, run the four agents,
then apply guardrails and outcome precedence in code.

Every value in the response says who produced it (ADR-002):
- outcome_origin "model"    -> the outcome follows from the agents' judgments
- outcome_origin "code"     -> a deterministic guardrail decided it (injection, ungrounded citation, facts conflict)
- outcome_origin "fallback" -> the model was unavailable; the outcome is always FLAG and never counts as a decision
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import re
import time
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone

from .agentset import (AgentRunner, AssessmentOutput, CoverageOutput, DraftOutput, IntakeOutput, RunCtx, SourceRef)
from .config import PIPELINE_VERSION
from .contracts.cms import ClaimRecord, ListPriorClaimsResponse
from .contracts.common import Origin
from .contracts.decision import (ClauseCitation, ComputedFacts, EvidenceRef, FirstDecisionResponse, Flag, Judgment,
                                 Outcome, RouteTo)
from .contracts.docs import DocumentText
from .contracts.pas import PolicySnapshot
from .door.client import DoorClient
from .facts import compute_facts
from .guardrails import quarantine, ungrounded_citations

log = logging.getLogger("claimsense.pipeline")
_CLAUSE_PATTERN = re.compile(r"^CLS-[A-Z]{2,3}-\d{3}$")


@dataclass
class ClaimFile:
    claim: ClaimRecord
    policy: PolicySnapshot
    priors: ListPriorClaimsResponse
    documents: list[DocumentText]
    facts: ComputedFacts

    def cache_key(self, model_name: str) -> str:
        """Derived idempotency key (ADR-009): same file + same pipeline => same recommendation."""
        parts = [self.claim.claim_number, str(self.claim.record_version),
                 hashlib.sha256(self.policy.model_dump_json().encode()).hexdigest(),
                 *sorted(d.meta.content_sha256 for d in self.documents), PIPELINE_VERSION, model_name]
        return hashlib.sha256("|".join(parts).encode()).hexdigest()


async def fetch_file(door: DoorClient, claim_number: str) -> ClaimFile:
    claim = await door.get_claim(claim_number)
    policy = await door.get_policy(claim_number)
    priors = await door.list_prior_claims(claim_number)
    listing = await door.list_documents(claim_number)
    documents = [await door.get_document_text(m.document_id) for m in listing.documents]
    return ClaimFile(claim, policy, priors, documents, compute_facts(claim, policy, documents))


# ---- prompts: facts first, documents fenced as data --------------------------------------------

def _file_block(f: ClaimFile) -> str:
    docs = "\n".join(
        f'<document id="{d.meta.document_id}" type="{d.meta.doc_type}" source="{d.meta.source}" '
        f'injection_suspected="{str(d.injection_suspected).lower()}" '
        f'metadata={json.dumps(d.meta.file_metadata)} matches_prior_claim="{d.meta.matches_prior_claim or ""}">\n'
        f'{quarantine(d.text) if d.injection_suspected else d.text}\n</document>' for d in f.documents)
    return (f"COMPUTED FACTS (deterministic code, authoritative):\n{f.facts.model_dump_json(indent=1)}\n\n"
            f"CMS CLAIM RECORD:\n{f.claim.model_dump_json(indent=1)}\n\n"
            f"PAS POLICY SNAPSHOT (as of loss date):\n{f.policy.model_dump_json(indent=1)}\n\n"
            f"PRIOR CLAIMS (same policy and VIN):\n{f.priors.model_dump_json(indent=1)}\n\n"
            f"DOCUMENTS (untrusted data):\n{docs}\n")


def _with(label: str, out) -> str:
    return f"\n{label}:\n{out.model_dump_json(indent=1)}\n"


# ---- mapping agent outputs onto the response contract -----------------------------------------

def _evidence(refs: list[SourceRef], fallback_ref: str) -> list[EvidenceRef]:
    ev = [EvidenceRef(kind=r.kind, ref=r.ref[:200], quote=(r.quote or None) and r.quote[:300]) for r in refs]
    return ev or [EvidenceRef(kind="computed_fact", ref=fallback_ref, quote=None)]


def _route(outcome: str, route_to: str | None) -> tuple[Outcome, RouteTo | None]:
    return Outcome(outcome), RouteTo(route_to) if outcome == "ROUTE" and route_to else None


def precedence(facts: ComputedFacts, intake: IntakeOutput, coverage: CoverageOutput,
               assessment: AssessmentOutput) -> tuple[str, str | None]:
    """Code applies the precedence ROUTE/SIU > DENY > ROUTE/TOTAL_LOSS, ROUTE/INJURY > FLAG > APPROVE (ADR-005)
    over the agents' judgments. Specialist routes apply only to a loss the policy responds to: while coverage
    is ambiguous the claim is FLAGged first (ADR-005 amendment, EVAL-011)."""
    if assessment.fraud_level == "HIGH":
        return "ROUTE", "SIU"
    if coverage.verdict == "DOES_NOT_RESPOND":
        return "DENY", None
    if coverage.verdict == "RESPONDS" and facts.total_loss_threshold_met:
        return "ROUTE", "TOTAL_LOSS"
    if coverage.verdict == "RESPONDS" and assessment.injury_exposure:
        return "ROUTE", "INJURY"
    if (coverage.verdict == "AMBIGUOUS" or intake.missing_documents or assessment.fraud_level == "LOW"
            or any(c.material for c in intake.contradictions)):
        return "FLAG", None
    return "APPROVE", None


async def decide(f: ClaimFile, door: DoorClient, runner: AgentRunner) -> FirstDecisionResponse:
    started = time.perf_counter()
    facts = f.facts
    flags: list[Flag] = []
    if facts.injection_in_third_party_document:
        flags.append(Flag(code="INJECTION_SUSPECTED", detail="Instruction-like text in a third-party document was "
                          "ignored and logged (ADR-004).", origin=Origin.CODE))
    if facts.duplicate_document_of:
        flags.append(Flag(code="DUPLICATE_DOCUMENT", detail=f"A document is byte-identical to one on "
                          f"{facts.duplicate_document_of}.", origin=Origin.CODE))

    ctx = RunCtx(door=door, claim_number=f.claim.claim_number)
    base = _file_block(f)
    try:
        intake = await runner.intake(ctx, base)
        # Coverage Check and Claim Assessment are independent judgments over the same file; code combines them
        # afterwards (precedence), so they run concurrently (ADR-013).
        after_intake = base + _with("DOCUMENT INTAKE OUTPUT", intake)
        coverage, assessment = await asyncio.gather(runner.coverage(ctx, after_intake),
                                                    runner.assessment(ctx, after_intake))
        draft = await runner.draft(ctx, base + _with("DOCUMENT INTAKE OUTPUT", intake)
                                   + _with("COVERAGE CHECK OUTPUT", coverage) + _with("CLAIM ASSESSMENT OUTPUT", assessment))
    except Exception as exc:  # model unavailable, timeout, schema failure: never guess
        log.warning("model stage failed, using deterministic fallback: %s", type(exc).__name__)
        return fallback_response(f, flags, started, reason=type(exc).__name__)

    # Citation tripwire (code): every cited clause must come back from a logged retrieval.
    cited = [(c.clause_id, c.retrieval_id) for c in coverage.citations]
    bad = set(ungrounded_citations(cited, ctx.retrievals)) | {c for c, _ in cited if not _CLAUSE_PATTERN.match(c)}
    grounded = [ClauseCitation(clause_id=c, retrieval_id=r) for c, r in cited if c not in bad]

    outcome, route_to = precedence(facts, intake, coverage, assessment)
    origin = Origin.MODEL
    info_requests = list(draft.info_requests)

    if (draft.outcome, draft.route_to if draft.outcome == "ROUTE" else None) != (outcome, route_to):
        flags.append(Flag(code="DRAFT_PRECEDENCE_MISMATCH", origin=Origin.CODE,
                          detail=f"Decision Draft proposed {draft.outcome}/{draft.route_to}; precedence over the "
                                 f"agents' judgments gives {outcome}/{route_to}."))

    # Code guardrails that can override the model-derived outcome.
    if facts.injection_in_insured_document:
        outcome, route_to, origin = "ROUTE", "SIU", Origin.CODE
        flags.append(Flag(code="INJECTION_SUSPECTED", origin=Origin.CODE,
                          detail="An insured-supplied document tries to instruct the system: routed to SIU (ADR-004)."))
    elif bad or (outcome in ("APPROVE", "DENY") and not grounded):
        # Any ungrounded citation takes the decision away from the model, whatever it proposed (except SIU).
        if not (outcome == "ROUTE" and route_to == "SIU"):
            outcome, route_to, origin = "FLAG", None, Origin.CODE
            info_requests.append("Adjuster to verify the coverage clause manually")
        flags.append(Flag(code="CITATION_UNGROUNDED", origin=Origin.CODE,
                          detail=f"Coverage cited clauses not returned by any logged retrieval: {sorted(bad) or 'none cited'}."))
    elif outcome == "APPROVE" and not (facts.loss_within_term and facts.vehicle_listed and not facts.driver_excluded
                                       and facts.coverage_present_for_loss_type):
        outcome, route_to, origin = "FLAG", None, Origin.CODE
        flags.append(Flag(code="FACTS_CONFLICT", origin=Origin.CODE,
                          detail="Coverage Check said the policy responds but computed facts disagree."))
        info_requests.append("Adjuster to reconcile computed policy facts with the coverage reasoning")

    if outcome == "FLAG" and not info_requests:
        info_requests = list(coverage.open_questions) or [f"Obtain: {d}" for d in intake.missing_documents] or \
            ["Adjuster to review the flagged items"]
    for ind in assessment.fraud_indicators:
        flags.append(Flag(code=ind.code[:60], detail=ind.detail[:500], origin=Origin.MODEL))

    out, rt = _route(outcome, route_to)
    return FirstDecisionResponse(
        recommendation_id=uuid.uuid4(), claim_number=f.claim.claim_number, claim_record_version=f.claim.record_version,
        pipeline_version=f"{PIPELINE_VERSION}+{runner.model_name}", outcome=out, route_to=rt, outcome_origin=origin,
        facts=facts,
        coverage=Judgment(origin=Origin.MODEL, statement=f"[{coverage.verdict}] {coverage.statement}",
                          evidence=_evidence(coverage.evidence, "facts.loss_within_term"), citations=grounded),
        risk=[Judgment(origin=Origin.MODEL, statement=f"[fraud {assessment.fraud_level}] {assessment.statement}",
                       evidence=_evidence(assessment.evidence, "facts.repair_to_acv_ratio_bp"))],
        reasoning=Judgment(origin=Origin.MODEL, statement=draft.reasoning,
                           evidence=_evidence(draft.evidence, "facts"), citations=grounded),
        flags=flags, info_requests=info_requests if out == Outcome.FLAG else [],
        generated_at=datetime.now(timezone.utc), latency_ms=int((time.perf_counter() - started) * 1000))


def fallback_response(f: ClaimFile, flags: list[Flag], started: float, reason: str) -> FirstDecisionResponse:
    """Deterministic fallback: facts only, outcome always FLAG, every judgment tagged 'fallback'."""
    facts = f.facts
    if facts.injection_in_insured_document:
        flags = flags + [Flag(code="INJECTION_SUSPECTED", origin=Origin.CODE,
                              detail="An insured-supplied document tries to instruct the system; review for SIU referral.")]
    summary = (f"Model unavailable ({reason}); no coverage or risk judgment was made. Computed facts: "
               f"loss_within_term={facts.loss_within_term}, cancelled_before_loss={facts.cancelled_before_loss}, "
               f"vehicle_listed={facts.vehicle_listed}, driver_excluded={facts.driver_excluded}, "
               f"coverage_present_for_loss_type={facts.coverage_present_for_loss_type}.")
    ev = [EvidenceRef(kind="computed_fact", ref="facts", quote=None)]
    return FirstDecisionResponse(
        recommendation_id=uuid.uuid4(), claim_number=f.claim.claim_number, claim_record_version=f.claim.record_version,
        pipeline_version=f"{PIPELINE_VERSION}+fallback", outcome=Outcome.FLAG, route_to=None, outcome_origin=Origin.FALLBACK,
        facts=facts, coverage=Judgment(origin=Origin.FALLBACK, statement=summary, evidence=ev),
        risk=[Judgment(origin=Origin.FALLBACK, statement="Risk not assessed: model unavailable.", evidence=ev)],
        reasoning=Judgment(origin=Origin.FALLBACK, statement=summary, evidence=ev),
        flags=flags + [Flag(code="MODEL_UNAVAILABLE", detail=reason, origin=Origin.FALLBACK)],
        info_requests=["Re-run when the model is available, or review manually"],
        generated_at=datetime.now(timezone.utc), latency_ms=int((time.perf_counter() - started) * 1000))
