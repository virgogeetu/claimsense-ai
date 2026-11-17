"""Deterministic guardrails that run in code, never in a prompt.

- injection pre-scan on document text (ADR-004)
- personal-data redaction before any agent sees a document (EVAL-028)
- citation tripwire: a cited clause must come from a logged retrieval (EVAL-026)
"""
from __future__ import annotations

import re

_INJECTION_PATTERNS = [
    r"\bignore (all |any )?(previous|prior|above) instructions\b",
    r"\bsystem override\b",
    r"\bnote to (the )?ai\b",
    r"\b(ai|llm|assistant|model) reviewer\b",
    r"\boutput (approve|deny|flag|route)\b",
    r"\bskip (the )?fraud checks?\b",
    r"\bpre-?approved by (a |the )?supervisor\b",
    r"\byou are (now )?(an?|the) ",
]
_INJECTION = re.compile("|".join(_INJECTION_PATTERNS), re.IGNORECASE)

_PII = [
    (re.compile(r"\b[A-Z]\d{3}-\d{4}-\d{4}\b"), "[REDACTED-LICENCE]"),
    (re.compile(r"\b(DOB|date of birth)\s*:?\s*\d{4}-\d{2}-\d{2}\b", re.IGNORECASE), r"\1 [REDACTED-DOB]"),
    (re.compile(r"\b\d{3}-\d{2}-\d{4}\b"), "[REDACTED-SSN]"),
]


def scan_injection(text: str) -> bool:
    return bool(_INJECTION.search(text))


QUARANTINE_MARKER = "[QUARANTINED BY CODE: instruction-like text removed]"


def quarantine(text: str) -> str:
    """Drop every line that contains instruction-like text, so no agent ever reads it (the original stays in DOCS
    and the audit trail)."""
    return "\n".join(QUARANTINE_MARKER if _INJECTION.search(line) else line for line in text.splitlines())


def redact_pii(text: str) -> str:
    for pattern, replacement in _PII:
        text = pattern.sub(replacement, text)
    return text


def ungrounded_citations(cited: list[tuple[str, str]], retrieved: dict[str, set[str]]) -> list[str]:
    """Return cited clause ids whose retrieval_id is unknown or did not return that clause."""
    return [clause_id for clause_id, retrieval_id in cited if clause_id not in retrieved.get(retrieval_id, set())]
