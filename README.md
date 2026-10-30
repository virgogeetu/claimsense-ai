# ClaimSense AI — Capstone

ClaimSense AI is a claims adjudication co-pilot for a motor insurer. Given a claim, it reads the file across the **claims management system (CMS)**, **policy administration system (PAS)** and **document store (DOCS)**. It returns a first decision (`APPROVE`, `DENY`, `FLAG` or `ROUTE`), the reasoning behind it, and citations to the evidence and policy clauses it relied on. A licensed adjuster confirms every outcome.

Deterministic code handles identity, access control, policy dates and money; judgment is the model's and is always cited. Synthetic data only.

Client: `[CLIENT]` (placeholder; find-and-replace when confirmed).

## Milestone 1 — Discovery and scoping (Week 1)

| # | Deliverable | File |
|---|---|---|
| 1 | Engagement charter (three client systems and integration points) | [01-engagement-charter.md](01-engagement-charter.md) |
| 2 | Stakeholder map + RACI | [02-stakeholders-raci.md](02-stakeholders-raci.md) |
| 3 | Four quantified success criteria | [03-success-criteria.md](03-success-criteria.md) |
| 4 | Architecture decisions (dated) | [DECISIONS.md](DECISIONS.md) |
| 5 | Initial 20 evaluation cases | [evals/cases.jsonl](evals/cases.jsonl) · [summary](evals/README.md) |
