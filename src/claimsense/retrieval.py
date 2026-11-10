"""Clause retrieval over the policy corpus: BM25 over heading + text, scoped to one policy form.

Deterministic and dependency-free so the same query always returns the same clause ids,
which is what the citation tripwire checks against (ADR-011).
"""
from __future__ import annotations

import math
import re
from collections import Counter

_STOP = set("a an and are as at be by for from has if in is it its of on or that the this to was we will with you your our".split())
_TOKEN = re.compile(r"[a-z0-9]+")


def tokenize(text: str) -> list[str]:
    return [t for t in _TOKEN.findall(text.lower()) if t not in _STOP]


class ClauseIndex:
    def __init__(self, clauses: list[dict], k1: float = 1.4, b: float = 0.75):
        self.clauses = clauses
        self.k1, self.b = k1, b
        self.docs = [tokenize(f"{c['heading']} {c['heading']} {c['text']}") for c in clauses]
        self.avg_len = sum(map(len, self.docs)) / max(len(self.docs), 1)
        df = Counter(t for d in self.docs for t in set(d))
        n = len(self.docs)
        self.idf = {t: math.log(1 + (n - f + 0.5) / (f + 0.5)) for t, f in df.items()}

    def search(self, query: str, policy_form: str, top_k: int = 5) -> list[tuple[dict, float]]:
        terms = tokenize(query)
        scored = []
        for clause, doc in zip(self.clauses, self.docs):
            if clause["policy_form"] != policy_form:
                continue
            tf = Counter(doc)
            score = 0.0
            for t in terms:
                if t in tf:
                    f = tf[t]
                    score += self.idf.get(t, 0.0) * f * (self.k1 + 1) / (f + self.k1 * (1 - self.b + self.b * len(doc) / self.avg_len))
            if score > 0:
                scored.append((clause, round(score, 4)))
        scored.sort(key=lambda x: (-x[1], x[0]["clause_id"]))
        return scored[:top_k]
