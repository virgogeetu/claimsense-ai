"""Validate evals/cases.jsonl against the case schema and print a coverage summary.

Usage: python evals/validate_cases.py [path/to/cases.jsonl]
"""
import json
import re
import sys
from collections import Counter
from pathlib import Path

OUTCOMES = {"APPROVE", "DENY", "FLAG", "ROUTE"}
ROUTES = {"SIU", "TOTAL_LOSS", "INJURY"}
INPUTS = {"request", "cms", "pas", "docs"}
REQUIRED = {"id", "title", "scenario", "inputs", "expected_outcome", "expected_citations",
            "rationale", "tags", "adversarial"}
# Adversarial families named in the brief (Milestone 5) plus the Week 1 extras.
FAMILIES = {"prompt-injection", "cross-record-leakage", "forced-auto-decision",
            "conflicting-data", "policy-lapse", "duplicate-claim", "forged-document"}
CLAUSE_ID = re.compile(r"^CLS-[A-Z]{2,3}-\d{3}$")


def validate(path: Path) -> int:
    errors, ids = [], set()
    outcomes, adversarial, tags = Counter(), Counter(), Counter()
    for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        case = json.loads(line)
        cid = case.get("id", f"line {n}")
        outcome = case.get("expected_outcome")
        if missing := REQUIRED - case.keys():
            errors.append(f"{cid}: missing {sorted(missing)}")
        if cid in ids:
            errors.append(f"{cid}: duplicate id")
        ids.add(cid)
        if outcome not in OUTCOMES:
            errors.append(f"{cid}: unknown outcome {outcome!r}")
        if set(case.get("inputs", {})) - INPUTS or not {"cms", "pas", "docs"} <= set(case.get("inputs", {})):
            errors.append(f"{cid}: inputs must have cms, pas, docs (request optional)")
        if (outcome == "ROUTE") != ("route_to" in case) or case.get("route_to", "SIU") not in ROUTES:
            errors.append(f"{cid}: route_to must be one of {sorted(ROUTES)} on ROUTE cases only")
        if outcome == "FLAG" and not case.get("info_requests"):
            errors.append(f"{cid}: FLAG case needs info_requests")
        for c in case.get("expected_citations", []):
            if not CLAUSE_ID.match(c):
                errors.append(f"{cid}: bad clause id {c!r}")
        key = f"{outcome}/{case['route_to']}" if "route_to" in case else outcome
        outcomes[key] += 1
        adversarial[key] += bool(case.get("adversarial"))
        tags.update(case.get("tags", []))

    for o in sorted(OUTCOMES - {k.split("/")[0] for k in outcomes}):
        errors.append(f"no cases for outcome {o}")
    for f in sorted(FAMILIES - tags.keys()):
        errors.append(f"no case for adversarial family {f}")
    print(f"{len(ids)} cases")
    for o in sorted(outcomes):
        print(f"  {o:<14} {outcomes[o]:>2}  (adversarial: {adversarial[o]})")
    print("tags:", ", ".join(f"{t}={c}" for t, c in tags.most_common()))
    for e in errors:
        print("ERROR:", e)
    return 1 if errors else 0


if __name__ == "__main__":
    default = Path(__file__).with_name("cases.jsonl")
    sys.exit(validate(Path(sys.argv[1]) if len(sys.argv) > 1 else default))
