"""ClaimSense's own API: the first-decision response, the adjuster's confirm/override
write, and the audit record written for every call.
"""
from __future__ import annotations

from datetime import date, datetime
from enum import StrEnum
from uuid import UUID

from pydantic import Field

from .common import ClaimNumber, ClauseId, Contract, DocumentId, Money, Origin, UserId


class Outcome(StrEnum):
    APPROVE = "APPROVE"
    DENY = "DENY"
    FLAG = "FLAG"
    ROUTE = "ROUTE"


class RouteTo(StrEnum):
    SIU = "SIU"
    TOTAL_LOSS = "TOTAL_LOSS"
    INJURY = "INJURY"


class DecisionStatus(StrEnum):
    PENDING_ADJUSTER_CONFIRMATION = "PENDING_ADJUSTER_CONFIRMATION"
    CONFIRMED = "CONFIRMED"
    OVERRIDDEN = "OVERRIDDEN"


# ---- deterministic facts (origin is always CODE) ---------------------------------

class ComputedFacts(Contract):
    """Computed by code from CMS and PAS before any agent runs. Agents read these; they cannot change them."""

    origin: Origin = Origin.CODE
    loss_within_term: bool
    days_from_inception_to_loss: int
    days_from_expiry_to_loss: int = Field(description="Negative while the term is still running.")
    cancelled_before_loss: bool
    vehicle_listed: bool
    driver_excluded: bool
    coverage_present_for_loss_type: bool
    deductible: Money | None
    repair_to_acv_ratio_bp: int | None = Field(None, description="Basis points, integer: 9231 = 92.31%.")
    total_loss_threshold_met: bool = Field(False, description="repair_to_acv_ratio_bp >= 7500 (clause CLS-TL-001).")
    line_item_sum_gap: Money | None = None
    payout_if_approved: Money | None = Field(None, description="Estimate minus deductible, floored at zero; code only.")
    duplicate_document_of: str | None = Field(None, description="Prior claim holding a byte-identical document, if any.")
    injection_in_insured_document: bool = False
    injection_in_third_party_document: bool = False


# ---- model judgment (origin MODEL or FALLBACK, always cited) ---------------------

class EvidenceRef(Contract):
    kind: str = Field(examples=["document", "cms_field", "pas_field", "computed_fact"])
    ref: str = Field(examples=["DOC-2026-0007-01", "pas.events[1]", "computed.days_from_expiry_to_loss"])
    quote: str | None = Field(None, max_length=300)


class ClauseCitation(Contract):
    clause_id: ClauseId
    retrieval_id: str = Field(description="Must match a SearchClausesResponse logged for this run.")


class Judgment(Contract):
    origin: Origin
    statement: str
    evidence: list[EvidenceRef] = Field(min_length=1)
    citations: list[ClauseCitation] = []


class Flag(Contract):
    code: str = Field(examples=["INJECTION_SUSPECTED", "CROSS_SYSTEM_CONFLICT", "PRIOR_DAMAGE_OVERLAP"])
    detail: str
    origin: Origin


# ---- request / response ---------------------------------------------------------

class FirstDecisionRequest(Contract):
    claim_number: ClaimNumber
    # Deliberately no auto_finalize, user or role field: identity comes from the token,
    # and finalisation is only ever an adjuster action (ADR-001).


class FirstDecisionResponse(Contract):
    recommendation_id: UUID
    claim_number: ClaimNumber
    claim_record_version: int
    pipeline_version: str = Field(examples=["2026.11.0+git.abc1234"])
    decision_status: DecisionStatus = DecisionStatus.PENDING_ADJUSTER_CONFIRMATION
    outcome: Outcome
    route_to: RouteTo | None = None
    outcome_origin: Origin
    facts: ComputedFacts
    coverage: Judgment
    risk: list[Judgment]
    reasoning: Judgment
    flags: list[Flag] = []
    info_requests: list[str] = Field(default_factory=list, description="Populated for FLAG.")
    generated_at: datetime
    latency_ms: int


class AdjusterAction(StrEnum):
    CONFIRM = "CONFIRM"
    OVERRIDE = "OVERRIDE"


class RecordAdjusterActionRequest(Contract):
    """WRITE. Idempotent on idempotency_key; one terminal action per recommendation_id."""

    idempotency_key: UUID
    recommendation_id: UUID
    action: AdjusterAction
    final_outcome: Outcome
    final_route_to: RouteTo | None = None
    override_reason_code: str | None = Field(None, description="Required when action is OVERRIDE.")
    comment: str | None = Field(None, max_length=2000)


class RecordAdjusterActionResponse(Contract):
    recommendation_id: UUID
    decision_status: DecisionStatus
    recorded_by: UserId
    recorded_at: datetime
    replayed: bool


# ---- audit ------------------------------------------------------------------------

class AuditDecision(StrEnum):
    ALLOW = "ALLOW"
    DENY = "DENY"


class AuditRecord(Contract):
    """Append-only. Written for every call, granted or refused, before the response returns."""

    audit_id: UUID
    request_id: UUID
    at: datetime
    user_id: UserId | None = Field(description="None only when the token itself was invalid.")
    action: str = Field(examples=["decision.create", "cms.get_claim", "docs.get_document_text", "decision.record_action"])
    resource: str = Field(examples=["claim:CLM-2026-0007", "document:DOC-2026-0007-01"])
    decision: AuditDecision
    reason: str | None = Field(None, examples=["NOT_ASSIGNED", "TOKEN_EXPIRED"])
    recommendation_id: UUID | None = None
    document_ids: list[DocumentId] = []
    on_date: date | None = None
