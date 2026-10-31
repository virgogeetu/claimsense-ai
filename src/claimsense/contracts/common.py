"""Shared types for every ClaimSense contract.

Money is always integer minor units (cents) plus an ISO currency code, so no
monetary value ever passes through a float or a model (ADR-010).
"""
from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Annotated
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

ClaimNumber = Annotated[str, StringConstraints(pattern=r"^CLM-\d{4}-\d{4}$")]
PolicyNumber = Annotated[str, StringConstraints(pattern=r"^PA-\d{6}$")]
DocumentId = Annotated[str, StringConstraints(pattern=r"^DOC-\d{4}-\d{4}-\d{2}$")]
ClauseId = Annotated[str, StringConstraints(pattern=r"^CLS-[A-Z]{2,3}-\d{3}$")]
Vin = Annotated[str, StringConstraints(pattern=r"^[A-HJ-NPR-Z0-9]{17}$")]
UserId = Annotated[str, StringConstraints(pattern=r"^[a-z]{3}-\d{3}$")]


class Contract(BaseModel):
    """Base for all contracts: strict, immutable, unknown fields rejected."""

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)


class Money(Contract):
    amount_minor: int = Field(description="Integer minor units, e.g. cents. Never a float.")
    currency: Annotated[str, StringConstraints(pattern=r"^[A-Z]{3}$")] = "USD"


class Origin(StrEnum):
    """Who produced a value in a response (ADR-002)."""

    CODE = "code"          # deterministic computation or lookup
    MODEL = "model"        # model judgment, always cited
    FALLBACK = "fallback"  # deterministic rule path used when the model is unavailable


class DocumentSource(StrEnum):
    INSURED = "INSURED"
    THIRD_PARTY = "THIRD_PARTY"


class Role(StrEnum):
    ADJUSTER = "ADJUSTER"
    SUPERVISOR = "SUPERVISOR"


class CallerContext(Contract):
    """Resolved from the bearer token in code; never taken from the request body."""

    user_id: UserId
    role: Role
    request_id: UUID
    received_at: datetime


class ErrorResponse(Contract):
    """Returned by every service on refusal or failure. Carries no claim data."""

    error_code: str = Field(examples=["NOT_ENTITLED", "NOT_FOUND", "IDEMPOTENCY_CONFLICT", "VALIDATION_FAILED"])
    message: str
    request_id: UUID
