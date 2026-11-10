"""Synthetic systems of record (CMS, PAS, DOCS) loaded from data/synthetic.

Only the governed door reads this module. Agents and the API never import it.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path


def _jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


@dataclass(frozen=True)
class Fixtures:
    claims: dict[str, dict]
    policies: dict[str, dict]
    documents: dict[str, dict]
    prior_claims: dict[str, dict]
    clauses: list[dict]
    users: dict[str, dict]

    def documents_for(self, claim_number: str) -> list[dict]:
        return [d for d in self.documents.values() if d["claim_number"] == claim_number]

    def supervisor_of(self, user_id: str) -> set[str]:
        return {u["user_id"] for u in self.users.values() if user_id in u.get("team", [])}


@lru_cache(maxsize=4)
def load_fixtures(data_dir: Path) -> Fixtures:
    return Fixtures(
        claims={c["claim_number"]: c for c in _jsonl(data_dir / "claims.jsonl")},
        policies={p["policy_number"]: p for p in _jsonl(data_dir / "policies.jsonl")},
        documents={d["document_id"]: d for d in _jsonl(data_dir / "documents.jsonl")},
        prior_claims={p["claim_number"]: p for p in _jsonl(data_dir / "prior_claims.jsonl")},
        clauses=_jsonl(data_dir / "clauses.jsonl"),
        users={u["user_id"]: u for u in json.loads((data_dir / "users.json").read_text(encoding="utf-8"))},
    )
