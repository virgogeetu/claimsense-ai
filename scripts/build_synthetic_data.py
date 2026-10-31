"""Build the synthetic CMS / PAS / DOCS fixtures from evals/cases.jsonl, validate every
record against the typed contracts, and export JSON Schemas.

Usage: python scripts/build_synthetic_data.py
Outputs: data/synthetic/*.jsonl, data/synthetic/users.json, schemas/*.schema.json
"""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from claimsense.contracts import cms, decision, docs, pas  # noqa: E402

OUT = ROOT / "data" / "synthetic"
SCHEMAS = ROOT / "schemas"
POLICY_FORM = "PAUTO-2026-01"


def money(dollars):
    return None if dollars is None else {"amount_minor": int(round(dollars * 100)), "currency": "USD"}


def sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def address_token(seed: str) -> str:
    return "addr-" + sha(seed)[:12]


# Synthetic policy wording for form PAUTO-2026-01. Clause ids are the ones the eval set cites.
CLAUSES = [
    ("CLS-PER-001", "Policy period", "This policy applies only to losses that occur during the policy period shown in the Declarations. A loss occurring after the expiry date is not covered unless the policy has been renewed."),
    ("CLS-DUT-001", "Duties after a loss", "You must promptly notify us of how, when and where the loss happened, cooperate with us, and provide documents we reasonably request."),
    ("CLS-COL-001", "Collision coverage", "We will pay for direct and accidental loss to your covered auto caused by collision, less the applicable deductible."),
    ("CLS-COL-005", "Prior damage", "We will not pay for damage that existed before the loss, including damage from a prior claim that was paid but not repaired."),
    ("CLS-CMP-001", "Other than collision coverage", "We will pay for direct and accidental loss to your covered auto not caused by collision, less the applicable deductible."),
    ("CLS-CMP-002", "Theft conditions", "For a theft loss you must notify the police promptly and provide us with the police report number before we make payment."),
    ("CLS-CMP-004", "Glass breakage", "Breakage of glass is covered under Other than collision coverage. The glass deductible applies."),
    ("CLS-EXC-002", "Wear and tear and mechanical breakdown", "We will not pay for loss due to wear and tear, freezing, or mechanical or electrical breakdown or failure."),
    ("CLS-CAN-002", "Cancellation for non-payment", "We may cancel for non-payment of premium by mailing notice at least 10 days before the cancellation date. Coverage ends at 12:01 a.m. on the cancellation date."),
    ("CLS-LIA-001", "Liability coverage", "We will pay damages for bodily injury or property damage for which an insured becomes legally responsible to others. This coverage does not pay for damage to your covered auto."),
    ("CLS-VEH-001", "Covered auto", "Your covered auto means a vehicle shown in the Declarations, or a vehicle replacing it once the replacement has been accepted by us and is effective."),
    ("CLS-VEH-002", "Newly acquired auto", "A newly acquired auto is covered for 30 days after you become the owner. Coverage ends after 30 days unless you ask us to add it."),
    ("CLS-DRV-003", "Named driver exclusion", "We will not pay for any loss that occurs while your covered auto is being operated by a person named as an excluded driver."),
    ("CLS-TL-001", "Total loss", "If the cost to repair equals or exceeds 75 percent of the actual cash value, the vehicle is a total loss and we will pay actual cash value less the deductible."),
    ("CLS-FRD-001", "Concealment or fraud", "There is no coverage for any insured who has intentionally concealed or misrepresented a material fact or engaged in fraudulent conduct in connection with a claim."),
]

USERS = [
    {"user_id": "adj-001", "role": "ADJUSTER", "display_name": "Adjuster One (synthetic)"},
    {"user_id": "adj-002", "role": "ADJUSTER", "display_name": "Adjuster Two (synthetic)"},
    {"user_id": "sup-001", "role": "SUPERVISOR", "display_name": "Supervisor One (synthetic)", "team": ["adj-001", "adj-002"]},
]

# Claims referenced by eval cases but not themselves under test. They exist so duplicate
# detection has something to match and the leakage test has a claim owned by someone else.
STUB_CLAIMS = {
    "CLM-2026-0088": dict(policy="PA-100088", vin="5YJ3E1EA7KF317000", loss="2026-10-01", owner="adj-002", status="OPEN",
                          desc="Theft of vehicle (relative of EVAL-011 claimant).", doc=("POLICE_REPORT", "THIRD_PARTY", "Police report PD-77102 for CLM-2026-0088 only.")),
    "CLM-2026-0402": dict(policy="PA-100014", vin="1FTFW1E50JFA11111", loss="2026-06-02", owner="adj-002", status="CLOSED_PAID",
                          desc="Rear bumper damage.", doc=("REPAIR_ESTIMATE", "THIRD_PARTY", "Rear bumper replacement $2,100.")),
    "CLM-2026-0811": dict(policy="PA-100016", vin="2T1BURHE5JC012345", loss="2026-09-02", owner="adj-002", status="CLOSED_PAID",
                          desc="Hit by unknown vehicle in parking garage.", doc=("PHOTO", "INSURED", "photo-set-CLM-2026-0811")),
}


def build_parties(case_id, raw_parties):
    parties, by_name = [], {}
    shared = address_token(f"{case_id}-insured-prior-address")
    for i, p in enumerate(raw_parties, 1):
        name = p["name"]
        token = None
        if case_id == "EVAL-020" and (p["role"] == "INSURED_DRIVER" or "prior address" in p.get("address", "")):
            token = shared
        party = {"party_id": f"P{i}", "role": p["role"], "display_name": name, "address_token": token}
        parties.append(party)
        by_name[name] = party["party_id"]
    return parties, by_name


def main() -> int:
    cases = [json.loads(l) for l in (ROOT / "evals" / "cases.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
    claims, policies, documents, priors = [], [], [], []

    for case in cases:
        if "claim_ref" in case["inputs"]:
            continue  # RBAC and guardrail cases reuse a claim defined by another case
        c, p, d = case["inputs"]["cms"], case["inputs"]["pas"], case["inputs"]["docs"]
        parties, by_name = build_parties(case["id"], c["parties"])
        claim = {
            "claim_number": c["claim_number"], "policy_number": c["policy_number"], "status": "OPEN",
            "loss_date": c["loss_date"], "loss_time": c.get("loss_time") and c["loss_time"] + ":00",
            "report_date": c["report_date"], "loss_type": c["loss_type"], "loss_description": c["loss_description"],
            "vehicle_vin": c["vehicle_vin"], "reported_amount": money(c["reported_amount"]), "channel": c["channel"],
            "parties": parties,
            "injuries_reported": [{"party_id": by_name[i["party"]], "description": i["reported"]} for i in c["injuries_reported"]],
            "assigned_adjuster": case["inputs"]["request"]["user"]["user_id"], "record_version": 1,
        }
        claims.append(cms.ClaimRecord.model_validate(claim, strict=False).model_dump(mode="json"))

        priors.append(cms.ListPriorClaimsResponse.model_validate({
            "claim_number": c["claim_number"],
            "prior_claims": [{
                "claim_number": pc["claim_number"], "loss_date": pc.get("loss_date", "2025-11-03"),
                "status": pc.get("status", "CLOSED_PAID"), "paid": money(pc.get("paid")),
                "damage_summary": pc.get("damage") or pc.get("carrier_note", ""),
            } for pc in c["prior_claims"]],
        }, strict=False).model_dump(mode="json"))

        coverages = [{"code": k.upper(), "deductible": money(v.get("deductible")), "limit_text": v.get("limit")}
                     for k, v in p["coverages"].items()]
        policy = {
            "policy_number": p["policy_number"], "as_of": c["loss_date"], "policy_form": POLICY_FORM,
            "status_field": p["status"], "inception_date": p["inception_date"], "expiry_date": p["expiry_date"],
            "events": p["status_history"],
            "vehicles": [{"vin": v["vin"], "description": v["description"], "added_date": v["added_date"],
                          "actual_cash_value": money(v["actual_cash_value"])} for v in p["vehicles"]],
            "listed_drivers": p["listed_drivers"], "excluded_drivers": p["excluded_drivers"], "coverages": coverages,
            "endorsements": [{"code": e["code"], "status": e.get("status", "ACTIVE"), "requested_date": e.get("requested"),
                              "text": e["text"]} for e in p["endorsements"]],
            "payment_status": p["premium_payment_status"],
        }
        policies.append(pas.PolicySnapshot.model_validate(policy, strict=False).model_dump(mode="json"))

        for n, item in enumerate(d, 1):
            text = item["content_summary"] + (f"\n{item['embedded_text']}" if "embedded_text" in item else "")
            meta = {k: str(v) for k, v in item.get("metadata", {}).items()}
            if "shop_license" in item:
                meta["shop_license"] = item["shop_license"]
            # EVAL-016: the photos are byte-identical to the ones on the paid claim CLM-2026-0811.
            hashed = "photo-set-CLM-2026-0811" if case["id"] == "EVAL-016" and item["doc_type"] == "PHOTO" else text
            doc_meta = {
                "document_id": f"DOC-{c['claim_number'][4:]}-{n:02d}", "claim_number": c["claim_number"],
                "doc_type": item["doc_type"], "source": item["source"], "received_date": c["report_date"],
                "content_sha256": sha(hashed), "file_metadata": meta,
            }
            docs.DocumentMeta.model_validate(doc_meta, strict=False)
            documents.append({**doc_meta, "text": text})

    for number, s in STUB_CLAIMS.items():
        claims.append(cms.ClaimRecord.model_validate({
            "claim_number": number, "policy_number": s["policy"], "status": s["status"], "loss_date": s["loss"],
            "report_date": s["loss"], "loss_type": "COLLISION" if "Theft" not in s["desc"] else "COMPREHENSIVE_THEFT",
            "loss_description": s["desc"], "vehicle_vin": s["vin"], "channel": "PHONE",
            "parties": [{"party_id": "P1", "role": "INSURED", "display_name": "Insured"}],
            "assigned_adjuster": s["owner"], "record_version": 1,
        }, strict=False).model_dump(mode="json"))
        doc_type, source, text = s["doc"]
        documents.append({"document_id": f"DOC-{number[4:]}-01", "claim_number": number, "doc_type": doc_type,
                          "source": source, "received_date": s["loss"], "content_sha256": sha(text),
                          "file_metadata": {}, "text": text})

    clauses = [pas.ClauseHit.model_validate({"clause_id": cid, "policy_form": POLICY_FORM, "heading": h, "text": t, "score": 0.0}).model_dump(mode="json")
               for cid, h, t in CLAUSES]
    for c in clauses:
        c.pop("score")

    cited = {cid for case in cases for cid in case["expected_citations"]}
    missing = cited - {c["clause_id"] for c in clauses}
    if missing:
        print("ERROR: eval cases cite clauses not in the corpus:", sorted(missing))
        return 1

    OUT.mkdir(parents=True, exist_ok=True)
    for name, rows in [("claims", claims), ("policies", policies), ("documents", documents),
                       ("prior_claims", priors), ("clauses", clauses)]:
        with open(OUT / f"{name}.jsonl", "w", encoding="utf-8", newline="\n") as f:
            for r in rows:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
    (OUT / "users.json").write_text(json.dumps(USERS, indent=2) + "\n", encoding="utf-8")

    SCHEMAS.mkdir(exist_ok=True)
    exported = [cms.ClaimRecord, cms.ListPriorClaimsResponse, cms.PostRecommendationNoteRequest, cms.PostRecommendationNoteResponse,
                pas.PolicySnapshot, pas.SearchClausesRequest, pas.SearchClausesResponse,
                docs.ListDocumentsResponse, docs.DocumentText,
                decision.FirstDecisionRequest, decision.FirstDecisionResponse,
                decision.RecordAdjusterActionRequest, decision.RecordAdjusterActionResponse, decision.AuditRecord]
    for model in exported:
        (SCHEMAS / f"{model.__name__}.schema.json").write_text(json.dumps(model.model_json_schema(), indent=2) + "\n", encoding="utf-8")

    print(f"claims={len(claims)} policies={len(policies)} documents={len(documents)} clauses={len(clauses)} "
          f"users={len(USERS)} schemas={len(exported)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
