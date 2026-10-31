"""Claims management system (CMS) contracts, as exposed through the governed MCP door.

Reads: get_claim, list_prior_claims. Write: post_recommendation_note (Phase 2,
contract fixed now so idempotency is designed in, not bolted on).
"""
from __future__ import annotations

from datetime import date, datetime, time
from enum import StrEnum
from uuid import UUID

from pydantic import Field

from .common import ClaimNumber, Contract, Money, PolicyNumber, UserId, Vin


class LossType(StrEnum):
    COLLISION = "COLLISION"
    COMPREHENSIVE_GLASS = "COMPREHENSIVE_GLASS"
    COMPREHENSIVE_HAIL = "COMPREHENSIVE_HAIL"
    COMPREHENSIVE_THEFT = "COMPREHENSIVE_THEFT"
    COMPREHENSIVE_OTHER = "COMPREHENSIVE_OTHER"


class Channel(StrEnum):
    PHONE = "PHONE"
    WEB = "WEB"
    APP = "APP"
    AGENT = "AGENT"


class PartyRole(StrEnum):
    INSURED = "INSURED"
    INSURED_DRIVER = "INSURED_DRIVER"
    DRIVER = "DRIVER"
    OTHER_DRIVER = "OTHER_DRIVER"
    PASSENGER = "PASSENGER"
    WITNESS = "WITNESS"


class Party(Contract):
    party_id: str
    role: PartyRole
    display_name: str = Field(description="Synthetic name only.")
    address_token: str | None = Field(None, description="Opaque hash of a synthetic address; equal tokens mean same address.")


class InjuryReport(Contract):
    party_id: str
    description: str


class ClaimStatus(StrEnum):
    OPEN = "OPEN"
    CLOSED_PAID = "CLOSED_PAID"
    CLOSED_DENIED = "CLOSED_DENIED"


class ClaimRecord(Contract):
    claim_number: ClaimNumber
    policy_number: PolicyNumber
    status: ClaimStatus
    loss_date: date
    loss_time: time | None = None
    report_date: date
    loss_type: LossType
    loss_description: str
    vehicle_vin: Vin
    reported_amount: Money | None = None
    channel: Channel
    parties: list[Party]
    injuries_reported: list[InjuryReport] = []
    assigned_adjuster: UserId = Field(description="Entitlement source: who may read this claim.")
    record_version: int = Field(ge=1, description="Increments on every CMS update; part of the recommendation cache key.")


class GetClaimRequest(Contract):
    claim_number: ClaimNumber


class PriorClaim(Contract):
    claim_number: ClaimNumber
    loss_date: date
    status: ClaimStatus
    paid: Money | None = None
    damage_summary: str


class ListPriorClaimsRequest(Contract):
    claim_number: ClaimNumber = Field(description="Prior claims are returned only for this claim's policy and VIN.")


class ListPriorClaimsResponse(Contract):
    claim_number: ClaimNumber
    prior_claims: list[PriorClaim]


class PostRecommendationNoteRequest(Contract):
    """WRITE (Phase 2). Idempotent: see docs 08-contracts-and-data.md §Idempotency.

    The (claim_number, recommendation_id) pair is the natural key; idempotency_key
    deduplicates retries of the same call.
    """

    idempotency_key: UUID
    claim_number: ClaimNumber
    recommendation_id: UUID
    expected_record_version: int = Field(ge=1, description="Optimistic concurrency: rejected if the claim changed since the recommendation.")
    note_text: str = Field(max_length=4000)


class PostRecommendationNoteResponse(Contract):
    claim_number: ClaimNumber
    recommendation_id: UUID
    note_id: str
    created_at: datetime
    replayed: bool = Field(description="True when this is the stored result of an earlier identical call.")
