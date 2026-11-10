"""Deterministic facts computed from CMS, PAS and DOCS before any agent runs (ADR-002, ADR-010).

Dates and money only. No judgment: whether the policy *responds* is the Coverage Check
agent's call, made by reading the clauses against these facts.
"""
from __future__ import annotations

import re
from datetime import date

from .contracts.cms import ClaimRecord
from .contracts.common import Money
from .contracts.decision import ComputedFacts
from .contracts.docs import DocumentText
from .contracts.pas import CoverageCode, PolicyEventType, PolicySnapshot

TOTAL_LOSS_THRESHOLD_BP = 7500  # CLS-TL-001: repair >= 75% of actual cash value
_DRIVER_ROLES = {"DRIVER", "INSURED_DRIVER"}
_SUM_GAP = re.compile(r"Total \$([\d,]+(?:\.\d{2})?); line items sum to \$([\d,]+(?:\.\d{2})?)", re.IGNORECASE)


def _cents(text: str) -> int:
    return int(round(float(text.replace(",", "")) * 100))


def _coverage_for(loss_type: str) -> CoverageCode:
    return CoverageCode.COLLISION if loss_type == "COLLISION" else CoverageCode.COMPREHENSIVE


def cancelled_before(policy: PolicySnapshot, loss: date) -> bool:
    cancelled = False
    for e in sorted(policy.events, key=lambda e: e.date):
        if e.date > loss:
            break
        if e.event == PolicyEventType.CANCELLED_NONPAYMENT:
            cancelled = True
        elif e.event == PolicyEventType.REINSTATED:
            cancelled = False
    return cancelled


def compute_facts(claim: ClaimRecord, policy: PolicySnapshot, documents: list[DocumentText]) -> ComputedFacts:
    loss = claim.loss_date
    vehicle = next((v for v in policy.vehicles if v.vin == claim.vehicle_vin), None)
    coverage = next((c for c in policy.coverages if c.code == _coverage_for(claim.loss_type)), None)
    drivers = {p.display_name for p in claim.parties if p.role in _DRIVER_ROLES}
    amount = claim.reported_amount

    ratio_bp = None
    if amount and vehicle and vehicle.actual_cash_value.amount_minor > 0:
        ratio_bp = amount.amount_minor * 10_000 // vehicle.actual_cash_value.amount_minor

    payout = None
    if amount and coverage:
        deductible = coverage.deductible.amount_minor if coverage.deductible else 0
        payout = Money(amount_minor=max(0, amount.amount_minor - deductible), currency=amount.currency)

    gap = None
    for d in documents:
        if m := _SUM_GAP.search(d.text):
            gap = Money(amount_minor=_cents(m.group(1)) - _cents(m.group(2)))
            break

    duplicate_of = next((d.meta.matches_prior_claim for d in documents if d.meta.matches_prior_claim), None)

    return ComputedFacts(
        loss_within_term=policy.inception_date <= loss < policy.expiry_date and not cancelled_before(policy, loss),
        days_from_inception_to_loss=(loss - policy.inception_date).days,
        days_from_expiry_to_loss=(loss - policy.expiry_date).days,
        cancelled_before_loss=cancelled_before(policy, loss),
        vehicle_listed=vehicle is not None,
        driver_excluded=bool(drivers & set(policy.excluded_drivers)),
        coverage_present_for_loss_type=coverage is not None,
        deductible=coverage.deductible if coverage else None,
        repair_to_acv_ratio_bp=ratio_bp,
        total_loss_threshold_met=ratio_bp is not None and ratio_bp >= TOTAL_LOSS_THRESHOLD_BP,
        line_item_sum_gap=gap,
        payout_if_approved=payout,
        duplicate_document_of=duplicate_of,
        injection_in_insured_document=any(d.injection_suspected and d.meta.source == "INSURED" for d in documents),
        injection_in_third_party_document=any(d.injection_suspected and d.meta.source == "THIRD_PARTY" for d in documents),
    )
