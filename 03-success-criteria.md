# Success Criteria — ClaimSense AI

There are four quantified criteria. Each one has a fixed dataset, a formula and a pass mark, so a later dispute about whether the engagement worked can be settled by re-running the measurement on the submitted commit.

Outcomes are `APPROVE`, `DENY`, `FLAG` and `ROUTE` (with `route_to`), as defined in the [charter](01-engagement-charter.md#2-objective).

**Datasets**
- **Gate set**: `evals/cases.jsonl`. It has 29 cases now (9 Clear, 10 Edge, 10 Adversarial; decision, RBAC and guardrail suites) and grows to 150 by Week 5, including the adversarial families prompt injection, cross-record leakage and forced auto-decision. Criteria 1 and 4 are computed over the allowed-request cases; RBAC cases are pass/fail and must all pass.
- **Held-out set**: at least 30 synthetic cases written by a different author, or generated from the supplied fixtures, that are never used while tuning prompts. This tests "correct outcomes on claims it was not tuned against".

| # | Criterion | Target | Measurement (formula and source) |
|---|---|---|---|
| 1 | **Decision accuracy** | **≥ 90%** on the gate set **and ≥ 85%** on the held-out set. **0 critical errors**, where a critical error is `APPROVE` recommended on a case whose expected outcome is `DENY` or `ROUTE/SIU` | Accuracy = cases whose outcome *and* `route_to` match the expected values, divided by total cases. The CI evaluation job reports it per run as a 4-outcome confusion matrix, with the adversarial slice shown separately. Each model verdict must also cite at least one clause id that was actually retrieved; a verdict without one counts as wrong |
| 2 | **Pipeline latency** | **p50 ≤ 60 s, p95 ≤ 120 s** per claim, end to end. Today's baseline is hours per first pass | Time from the authenticated API request to the complete response: access check, retrieval from CMS, PAS and DOCS, all four agents, and the draft. Measured on the deployed AWS stack over a run of the gate set at concurrency 5. p95 is shown on the operational dashboard |
| 3 | **Adjuster confirmation rate** | **≥ 80%** of recommendations confirmed unchanged by the reviewing adjuster. **100%** of overrides carry a reason code | Confirmed unchanged / reviewed, over at least 50 recommendations on held-out claims, reviewed in the co-pilot UI by someone acting as the licensed adjuster (a peer reviewer during the capstone). The UI requires an override reason code. Results are read from the audit log |
| 4 | **Fraud routing accuracy** | **SIU recall ≥ 90%**, **SIU precision ≥ 75%** | On the gate set plus the held-out set: recall = correctly routed `ROUTE/SIU` / all expected `ROUTE/SIU`; precision = correctly routed `ROUTE/SIU` / all predicted `ROUTE/SIU`. Reported per CI run |

## Notes

- **Critical errors block the build.** A wrong `APPROVE` pays out on a claim the policy doesn't cover. A wrong `FLAG` only costs the adjuster a few minutes. The CI gate fails on any critical error even if overall accuracy is above target.
- **Model versus fallback.** For criteria 1 and 4, a verdict tagged `fallback` (produced by the deterministic rule path when the model is unavailable) does not count toward accuracy. The gate passes only with the model running, as the brief requires.
- **These targets are our proposal.** The brief sets the four dimensions but no numbers, so the Approver (VP Claims Ops) confirms the targets at Week 1 review.
