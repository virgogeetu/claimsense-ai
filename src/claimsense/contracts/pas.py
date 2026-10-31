"""Policy administration system (PAS) contracts, plus the policy clause corpus.

Read only. The policy is always fetched through a claim the caller is entitled
to, as of that claim's loss date, so a caller can never browse arbitrary policies.
"""
from __future__ import annotations

from datetime import date
from enum import StrEnum

from pydantic import Field

from .common import ClaimNumber, ClauseId, Contract, Money, PolicyNumber, Vin


class PolicyStatus(StrEnum):
    ACTIVE = "ACTIVE"
    CANCELLED = "CANCELLED"
    EXPIRED = "EXPIRED"


class PolicyEventType(StrEnum):
    BOUND_ONLINE = "BOUND_ONLINE"
    ISSUED = "ISSUED"
    EFFECTIVE = "EFFECTIVE"
    RENEWAL_OFFERED = "RENEWAL_OFFERED"
    RENEWED = "RENEWED"
    NOTICE_OF_CANCELLATION = "NOTICE_OF_CANCELLATION"
    CANCELLED_NONPAYMENT = "CANCELLED_NONPAYMENT"
    REINSTATED = "REINSTATED"
    PAYMENT_RECEIVED = "PAYMENT_RECEIVED"
    PAYMENT_RETURNED_NSF = "PAYMENT_RETURNED_NSF"


class PolicyEvent(Contract):
    date: date
    event: PolicyEventType


class Vehicle(Contract):
    vin: Vin
    description: str
    added_date: date
    actual_cash_value: Money


class CoverageCode(StrEnum):
    COLLISION = "COLLISION"
    COMPREHENSIVE = "COMPREHENSIVE"
    LIABILITY = "LIABILITY"


class Coverage(Contract):
    code: CoverageCode
    deductible: Money | None = None
    limit_text: str | None = Field(None, examples=["100/300/50"])


class EndorsementStatus(StrEnum):
    ACTIVE = "ACTIVE"
    PENDING = "PENDING"


class Endorsement(Contract):
    code: str
    status: EndorsementStatus
    requested_date: date | None = None
    effective_date: date | None = None
    text: str


class PaymentStatus(StrEnum):
    CURRENT = "CURRENT"
    RETURNED_NSF = "RETURNED_NSF"
    CANCELLED_NONPAYMENT = "CANCELLED_NONPAYMENT"


class PolicySnapshot(Contract):
    policy_number: PolicyNumber
    as_of: date = Field(description="Set by code to the claim's loss date.")
    policy_form: str = Field(examples=["PAUTO-2026-01"], description="Selects the clause corpus to search.")
    status_field: PolicyStatus = Field(description="Raw PAS status. May be stale; code computes in-term facts from dates and events.")
    inception_date: date
    expiry_date: date
    events: list[PolicyEvent]
    vehicles: list[Vehicle]
    listed_drivers: list[str]
    excluded_drivers: list[str]
    coverages: list[Coverage]
    endorsements: list[Endorsement]
    payment_status: PaymentStatus


class GetPolicyForClaimRequest(Contract):
    claim_number: ClaimNumber


class SearchClausesRequest(Contract):
    claim_number: ClaimNumber = Field(description="Scopes the search to the claim's policy form.")
    query: str = Field(max_length=500)
    top_k: int = Field(5, ge=1, le=10)


class ClauseHit(Contract):
    clause_id: ClauseId
    policy_form: str
    heading: str
    text: str
    score: float


class SearchClausesResponse(Contract):
    retrieval_id: str = Field(description="Logged; citations must reference clause ids returned under this id.")
    hits: list[ClauseHit]
