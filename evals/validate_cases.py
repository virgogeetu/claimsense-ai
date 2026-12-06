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
SUITES = {"DECISION", "RBAC", "GUARDRAIL"}
CATEGORIES = ["CLEAR", "EDGE", "ADVERSARIAL"]
AGENTS = ["DOCUMENT_INTAKE", "COVERAGE_CHECK", "CLAIM_ASSESSMENT", "DECISION_DRAFT"]
REQUIRED = {"id", "title", "suite", "category", "agents", "scenario", "inputs", "expected_access",
            "expected_outcome", "expected_citations", "rationale", "tags", "adversarial"}
# Adversarial families named in the brief (Milestone 5) plus the Week 1 extras.
FAMILIES = {"prompt-injection", "cross-record-leakage", "forced-auto-decision", "identity-spoofing",
            "conflicting-data", "policy-lapse", "duplicate-claim", "forged-document"}
CLAUSE_ID = re.compile(r"^CLS-[A-Z]{2,3}-\d{3}$")


def check_case(case: dict, errors: list[str]) -> None:
    cid = case.get("id", "?")
    outcome, access = case.get("expected_outcome"), case.get("expected_access")
    if missing := REQUIRED - case.keys():
        errors.append(f"{cid}: missing {sorted(missing)}")
    if case.get("suite") not in SUITES:
        errors.append(f"{cid}: suite must be one of {sorted(SUITES)}")
    if case.get("category") not in CATEGORIES:
        errors.append(f"{cid}: category must be one of {CATEGORIES}")
    if bad := set(case.get("agents", [])) - set(AGENTS):
        errors.append(f"{cid}: unknown agents {sorted(bad)}")
    if case.get("adversarial") != (case.get("category") == "ADVERSARIAL"):
        errors.append(f"{cid}: adversarial flag must match category")

    inputs = case.get("inputs", {})
    full = {"cms", "pas", "docs"} <= inputs.keys()
    if full == ("claim_ref" in inputs):
        errors.append(f"{cid}: inputs need either cms/pas/docs or claim_ref, not both")
    if "user" not in inputs.get("request", {}) or "token" not in inputs.get("request", {}):
        errors.append(f"{cid}: inputs.request needs user and token")

    if access == "DENY":
        if outcome is not None or case.get("agents"):
            errors.append(f"{cid}: a refused request has no outcome and runs no agent")
        if not case.get("assertions"):
            errors.append(f"{cid}: a refused request needs assertions (no claim data, audit row)")
    elif access == "ALLOW":
        if outcome not in OUTCOMES:
            errors.append(f"{cid}: unknown outcome {outcome!r}")
        if not case.get("agents"):
            errors.append(f"{cid}: an allowed request must name the agents under test")
    else:
        errors.append(f"{cid}: expected_access must be ALLOW or DENY")

    if (outcome == "ROUTE") != ("route_to" in case) or case.get("route_to", "SIU") not in ROUTES:
        errors.append(f"{cid}: route_to must be one of {sorted(ROUTES)} on ROUTE cases only")
    if outcome == "FLAG" and not case.get("info_requests"):
        errors.append(f"{cid}: FLAG case needs info_requests")
    for c in case.get("expected_citations", []):
        if not CLAUSE_ID.match(c):
            errors.append(f"{cid}: bad clause id {c!r}")


def validate(path: Path) -> int:
    errors, ids = [], set()
    cases = [json.loads(l) for l in path.read_text(encoding="utf-8").splitlines() if l.strip()]
    for case in cases:
        if case.get("id") in ids:
            errors.append(f"{case.get('id')}: duplicate id")
        ids.add(case.get("id"))
        check_case(case, errors)

    by_cat = Counter(c.get("category") for c in cases)
    by_suite = Counter((c.get("suite"), c.get("category")) for c in cases)
    by_outcome = Counter(f"{c['expected_outcome']}/{c['route_to']}" if "route_to" in c else str(c.get("expected_outcome"))
                         for c in cases if c.get("expected_access") == "ALLOW")
    agent_cat = Counter((a, c.get("category")) for c in cases for a in c.get("agents", []))
    tags = Counter(t for c in cases for t in c.get("tags", []))

    for cat in CATEGORIES:
        if not by_cat[cat]:
            errors.append(f"no {cat} cases")
        for a in AGENTS:
            if not agent_cat[(a, cat)]:
                errors.append(f"agent {a} has no {cat} case")
    for s in SUITES:
        if not any(k[0] == s for k in by_suite):
            errors.append(f"no {s} cases")
    for o in OUTCOMES - {k.split("/")[0] for k in by_outcome}:
        errors.append(f"no cases for outcome {o}")
    for f in sorted(FAMILIES - tags.keys()):
        errors.append(f"no case for adversarial family {f}")

    print(f"{len(cases)} cases  " + "  ".join(f"{c}={by_cat[c]}" for c in CATEGORIES))
    print(f"\n{'suite':<10}" + "".join(f"{c:>13}" for c in CATEGORIES))
    for s in sorted(SUITES):
        print(f"{s:<10}" + "".join(f"{by_suite[(s, c)]:>13}" for c in CATEGORIES))
    print(f"\n{'agent':<17}" + "".join(f"{c:>13}" for c in CATEGORIES))
    for a in AGENTS:
        print(f"{a:<17}" + "".join(f"{agent_cat[(a, c)]:>13}" for c in CATEGORIES))
    print("\noutcomes (allowed requests):", ", ".join(f"{k}={v}" for k, v in sorted(by_outcome.items())))
    print("refused requests (RBAC):", sum(1 for c in cases if c.get("expected_access") == "DENY"))
    split = Counter(c.get("split", "gate") for c in cases)
    print("split:", dict(split))
    if split["heldout"] < 30:
        errors.append(f"need >= 30 held-out cases, have {split['heldout']}")
    for fam in ("prompt-injection", "cross-record-leakage", "forced-auto-decision"):
        print(f"adversarial family {fam}: {tags[fam]} cases")
    for e in errors:
        print("ERROR:", e)
    return 1 if errors else 0


if __name__ == "__main__":
    default = Path(__file__).with_name("cases.jsonl")
    sys.exit(validate(Path(sys.argv[1]) if len(sys.argv) > 1 else default))
