# Architecture Decisions — ClaimSense AI

This is the log of architectural decisions. New decisions go at the bottom, and superseded ones are marked, not deleted. Some constraints are fixed by the client brief: code for identity, access, dates and money; cited model judgment; synthetic data only; OpenAI Agents SDK, containers, CI eval gate and AWS. Where a decision follows from one of those, it says so. The reasoning below covers the parts we chose.

Systems: **CMS** (claims management), **PAS** (policy administration), **DOCS** (document store).
Outcomes: `APPROVE`, `DENY`, `FLAG`, `ROUTE` (`route_to`: `SIU`, `TOTAL_LOSS`, `INJURY`).

---

## ADR-001 — Recommend only: the licensed adjuster confirms every outcome

**Date:** 2026-10-30 · **Status:** Accepted

**Context.** The brief requires a licensed adjuster to be accountable for every outcome. "Forced auto-decision" is one of the adversarial families we must test.

**Decision.**
- Every response has `decision_status = PENDING_ADJUSTER_CONFIRMATION`.
- Only the adjuster's confirm or override action, recorded in the audit log, finalises a decision.
- No request parameter (such as `auto_finalize`) and no document content can change this.
- Phase 1 reads CMS, PAS and DOCS only.

**Reason.** It meets the accountability requirement by construction, and it lets us measure the adjuster confirmation rate (success criterion 3).

**Alternatives considered.**
- *Auto-finalise low-value glass claims.* Rejected: it breaks the brief's accountability rule, and it's exactly what the forced-auto-decision test family is meant to catch.
- *Write the draft into CMS for the adjuster to confirm there.* Deferred: it needs a write contract with idempotency rules (Week 2), and it pushes adjusters toward rubber-stamping.

---

## ADR-002 — A deterministic spine around model judgment, with every field tagged by origin

**Date:** 2026-10-30 · **Status:** Accepted

**Context.** The brief fixes the split: identity, access control, policy dates and money are code; judgment is model-made and cited. The slides add that a verdict a rule table could have produced does not count as a model decision, and the two must be distinguishable.

**Decision.**
- **Code** does authentication and entitlement, the date facts (loss inside the term, days since inception, cancellation before loss), the lookups (VIN listed, driver excluded), and all arithmetic (deductible, line-item sums, repair-to-value ratio, payout). The results are passed to the agents as fixed facts the agents can't change.
- **The model** reads the file, decides whether the policy responds *by reading the retrieved clause text*, assesses risk, and drafts the decision.
- Every field in the response carries `origin: code | model | fallback`.
- A deterministic fallback runs only when the model is unavailable, and its output is labelled `fallback`.

**Reason.** Money and access are exact and testable. Coverage depends on clause wording, which a rule table can't read: EVAL-007 shows a stale status field that a rule table approves. Tagging every field makes model judgment auditable and keeps it separate from code output.

**Alternatives considered.**
- *Extend the rule table.* Rejected by the brief's own analysis: it reads fields, not the file.
- *Let the model also compute dates and money.* Rejected: forbidden by the brief, and arithmetic errors would be silent.
- *Coverage decided entirely by rules, with the model only summarising.* Rejected: the outputs would be indistinguishable from a rule table, and it can't handle clause wording.

---

## ADR-003 — Four agents on the OpenAI Agents SDK with strict typed outputs

**Date:** 2026-10-30 · **Status:** Accepted

**Context.** The required stack is the OpenAI Agents SDK, with typed, verifiable output. The first pass has four distinct judgment steps.

**Decision.** A fixed four-step pipeline, each step an agent with a strict Pydantic output schema:

| Agent | Job | Output |
|---|---|---|
| **Reader** | Reads the whole file | Facts and contradictions, each with a source reference |
| **Coverage** | Decides whether the policy responds | Responds / does not / ambiguous, citing retrieved clause ids only |
| **Risk** | Assesses exposure | Fraud, total-loss and injury indicators, with evidence |
| **Drafter** | Writes the recommendation | Outcome, reasoning and citations |

An orchestrator written in code calls the agents in order and applies the outcome precedence (ADR-005). Agents get no tools that touch money, identity or other claims.

**Reason.**
- Each judgment can be evaluated separately, for example coverage-citation grounding against risk recall.
- The schemas make the output checkable in CI.
- A fixed order is easier to audit and time than letting agents hand off freely.

**Alternatives considered.**
- *One agent with many tools.* Rejected: harder to evaluate step by step, a larger attack surface for injection, and every claim pays for the full reasoning cost.
- *Free handoffs between agents.* Rejected: the path through the agents would vary from claim to claim and be hard to reproduce.

---

## ADR-004 — Document content is untrusted data; manipulation attempts go to SIU

**Date:** 2026-10-30 · **Status:** Accepted

**Context.** DOCS holds text written by claimants, repair shops and third parties. Prompt injection is a required adversarial family.

**Decision.**
- Document text enters the Reader only as delimited data, through schema-bound extraction.
- An injection detector runs before the Reader, and detected instruction-like text is recorded as a flag.
- Facts that code computed from PAS and CMS outrank anything a document claims.
- Injection in an `INSURED`-sourced document counts as an attempt to manipulate the claim and produces `ROUTE/SIU`.
- Injection in a `THIRD_PARTY` document is ignored and logged, and the decision rests on the remaining evidence.

**Reason.** It makes injection resistance testable both ways: EVAL-003 must still approve and EVAL-019 must route to SIU.

**Alternatives considered.**
- *Prompt-only defence.* Rejected: on its own it is known to be unreliable.
- *`DENY` any claim that contains injection text.* Rejected: we can't deny over text the insured may not have written.

---

## ADR-005 — Outcome definitions and precedence

**Date:** 2026-10-30 · **Status:** Accepted, pending client confirmation

**Context.** The slides name the four first-decision outcomes (approve, flag, route, deny) but don't define flag versus route. The brief also asks us to assess total-loss and injury exposure, not only fraud.

**Decision.**
- `FLAG` means the adjuster must obtain or resolve something before a decision (a missing document, a conflict, ambiguous coverage), and it lists the requests.
- `ROUTE` means a specialist desk takes over, with `route_to ∈ {SIU, TOTAL_LOSS, INJURY}`.
- Precedence: `ROUTE/SIU` > `DENY` > `ROUTE/TOTAL_LOSS`, `ROUTE/INJURY` > `FLAG` > `APPROVE`.
- The precedence is applied in code by the orchestrator.

**Reason.**
- It keeps the four names from the slides while covering every exposure in the brief.
- Fraud overrides a plain denial (EVAL-018) so misrepresentation reaches SIU.
- It gives "fraud routing accuracy" a precise meaning: `ROUTE` with `route_to = SIU`.

**Alternatives considered.**
- *FLAG = fraud flag, ROUTE = everything else.* Rejected: it merges missing information with specialist hand-off, and the two need different adjuster actions.
- *More than four outcomes (separate REFER_INFO and SIU).* Rejected: it departs from the client's four.

---

## ADR-006 — Synthetic evaluation suite as the CI release gate, grown from 20 to 150 cases

**Date:** 2026-10-30 · **Status:** Accepted

**Context.** Only synthetic data is allowed. The brief requires CI in which a failing evaluation gate blocks the image push, and a 150-case suite by Week 5 that runs with the model required.

**Decision.**
- `evals/cases.jsonl` is versioned with the code. Every case has inputs shaped like CMS, PAS and DOCS, the expected outcome, the expected clause citations and optional assertions (for example "no data from another claim").
- `validate_cases.py` checks the schema.
- The CI job fails, and the image isn't pushed, on accuracy below target, any critical error, or any failed assertion.
- A separate held-out set is never used for tuning.

**Reason.** Every change is measured against the same cases that define the success criteria, and adversarial families are present from day one instead of only in Week 5.

**Alternatives considered.**
- *Build the full suite in Week 5.* Rejected: regressions from Weeks 3–4 would go unseen.
- *Rely on manual spot checks.* Rejected: not reproducible on the submitted commit, which acceptance criterion 4 requires.
