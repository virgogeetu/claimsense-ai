"""Document store (DOCS) contracts. Read only.

Document text is returned as data with a provenance label; it is never placed in
an instruction position (ADR-004).
"""
from __future__ import annotations

from datetime import date, datetime
from enum import StrEnum

from pydantic import Field

from .common import ClaimNumber, Contract, DocumentId, DocumentSource


class DocType(StrEnum):
    FNOL_FORM = "FNOL_FORM"
    POLICE_REPORT = "POLICE_REPORT"
    REPAIR_ESTIMATE = "REPAIR_ESTIMATE"
    REPAIR_INVOICE = "REPAIR_INVOICE"
    TOW_INVOICE = "TOW_INVOICE"
    PHOTO = "PHOTO"
    CLAIMANT_STATEMENT = "CLAIMANT_STATEMENT"
    MEDICAL_NOTE = "MEDICAL_NOTE"
    MECHANIC_REPORT = "MECHANIC_REPORT"
    BILL_OF_SALE = "BILL_OF_SALE"


class DocumentMeta(Contract):
    document_id: DocumentId
    claim_number: ClaimNumber
    doc_type: DocType
    source: DocumentSource
    received_date: date
    content_sha256: str = Field(pattern=r"^[0-9a-f]{64}$", description="Equal hashes across claims are a duplicate signal.")
    file_metadata: dict[str, str] = Field(default_factory=dict, examples=[{"pdf_producer": "Photo editor 24.1"}])
    matches_prior_claim: ClaimNumber | None = Field(
        None, description="Set by the door when the same hash exists on a prior claim of the same policy and VIN.")


class ListDocumentsRequest(Contract):
    claim_number: ClaimNumber


class ListDocumentsResponse(Contract):
    claim_number: ClaimNumber
    documents: list[DocumentMeta]


class GetDocumentTextRequest(Contract):
    document_id: DocumentId = Field(description="Server checks the document's claim is one the caller is entitled to.")


class DocumentText(Contract):
    meta: DocumentMeta
    text: str = Field(description="Extracted text. Untrusted data.")
    injection_suspected: bool = Field(description="Set by the deterministic pre-scan before any agent sees the text.")
    extracted_at: datetime
