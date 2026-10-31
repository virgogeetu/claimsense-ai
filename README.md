# ClaimSense AI — Capstone

ClaimSense AI is a claims adjudication co-pilot for a motor insurer. Given a claim, it reads the file across the **claims management system (CMS)**, **policy administration system (PAS)** and **document store (DOCS)**. It returns a first decision (`APPROVE`, `DENY`, `FLAG` or `ROUTE`), the reasoning behind it, and citations to the evidence and policy clauses it relied on. A licensed adjuster confirms every outcome.

Deterministic code handles identity, access control, policy dates and money; judgment is the model's and is always cited. Synthetic data only.

Client: ClaimSense AI, a motor insurer.

## Milestone 1 — Discovery and scoping (Week 1)

| # | Deliverable | File |
|---|---|---|
| 1 | Engagement charter (three client systems and integration points) | [01-engagement-charter.md](01-engagement-charter.md) |
| 2 | Stakeholder map + RACI | [02-stakeholders-raci.md](02-stakeholders-raci.md) |
| 3 | Four quantified success criteria | [03-success-criteria.md](03-success-criteria.md) |
| 4 | Architecture decisions (dated) | [DECISIONS.md](DECISIONS.md) |
| 5 | Initial evaluation cases (29: Clear / Edge / Adversarial; decision, RBAC, guardrail) | [evals/cases.jsonl](evals/cases.jsonl) · [summary](evals/README.md) |

## Milestone 2 — SoW, pricing and architecture (Week 2)

| # | Deliverable | File |
|---|---|---|
| 1 | Statement of work (scope, acceptance, IP, data annex, timeline) | [04-statement-of-work.md](04-statement-of-work.md) |
| 2 | Architecture diagram: labelled data flows, code/model boundary, stack-choice matrix | [05-architecture.md](05-architecture.md) |
| 3 | Pricing model with assumptions and margin check | [06-pricing-model.md](06-pricing-model.md) |
| 4 | Risk register (five risks, likelihood × impact, mitigation) | [07-risk-register.md](07-risk-register.md) |
| 5 | Typed contracts for CMS, PAS, DOCS + idempotency rules | [08-contracts-and-data.md](08-contracts-and-data.md) · [src/claimsense/contracts/](src/claimsense/contracts/) · [schemas/](schemas/) |
| 6 | Synthetic data shapes and fixtures | [data/synthetic/](data/synthetic/) (built by `scripts/build_synthetic_data.py`) |
| — | Security questionnaire answers (supports the SoW data annex) | [09-security-questionnaire.md](09-security-questionnaire.md) |
| — | Cloud account provisioned, with evidence | *Pending: needs your AWS account* |
| — | Architecture decisions ADR-007 to ADR-010 | [DECISIONS.md](DECISIONS.md) |

```bash
pip install -e .
python scripts/build_synthetic_data.py
python evals/validate_cases.py
```
