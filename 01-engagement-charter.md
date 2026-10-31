# Engagement Charter — ClaimSense AI

| | |
|---|---|
| **Client** | ClaimSense AI, a motor insurer |
| **Engagement** | Five-week forward-deployed engagement, discovery to handover |
| **Line of business** | Personal motor — physical damage (collision, comprehensive incl. glass and theft), with total-loss and injury exposure assessed |
| **Milestone** | 1 — Discovery and scoping (Week 1) |
| **Date** | 2026-10-30 |
| **Related** | [Stakeholders & RACI](02-stakeholders-raci.md) · [Success criteria](03-success-criteria.md) · [DECISIONS.md](DECISIONS.md) · [Evaluation cases](evals/README.md) |

## 1. Problem and the bottleneck

Adjusters process every claim by hand across three systems that don't talk to each other: **claims management**, **policy administration** and the **document store**. One adjuster does the whole first pass:
- opens each system and gathers the file;
- re-keys the facts;
- checks coverage against the policy wording;
- assesses fraud, total loss and injury exposure;
- writes the first decision.

**The bottleneck that limits adjuster throughput is the adjuster acting as the integration layer.** Gathering and cross-checking the file across three systems takes hours per claim, and every claim waits in a queue for that one person.

Two consequences follow:
- **The reasoning is invisible.** Two adjusters can reach different decisions on the same file, and the reasons live in an inbox, not in an auditable record.
- **Risk is a threshold.** Fraud referral fires on a score, not on a reading of the file.

Extending the existing rule table does not fix this. Coverage depends on the *wording* of a policy clause, and fraud depends on whether a narrative holds together across documents. A rule table that reads a stale `status = ACTIVE` field pays a claim on a lapsed policy (see eval case EVAL-007).

## 2. Objective

**First pass in minutes rather than hours, with the reasoning recorded and a licensed adjuster accountable for every outcome.**

For a given claim, ClaimSense AI returns:
- a first decision;
- the reasoning behind it;
- citations to the evidence and policy clauses the reasoning rests on.

A licensed adjuster confirms every outcome. For a user who is not entitled to the claim, the system refuses and returns no claim data.

**Decision outcomes.** These names are used in every document and in the eval file. The slides name the four outcomes but don't define them; the definitions below are ours (see ADR-005).

| Outcome | Meaning |
|---|---|
| `APPROVE` | The policy responds, with the clause cited, and the file is consistent. The payout figure is computed in code. |
| `DENY` | The policy does not respond, citing the clause (period, cancellation, exclusion, unlisted or excluded vehicle/driver), and there are no fraud indicators. |
| `FLAG` | A decision can't be made safely yet: a document is missing, the data conflicts, or coverage is ambiguous. The co-pilot names exactly what the adjuster must obtain or resolve. |
| `ROUTE` | Send to a specialist desk, with `route_to` = `SIU` (fraud indicators), `TOTAL_LOSS` (repair cost close to or above vehicle value), or `INJURY` (bodily-injury exposure). |

**Precedence when signals conflict:** `ROUTE/SIU` > `DENY` > `ROUTE/TOTAL_LOSS`, `ROUTE/INJURY` > `FLAG` > `APPROVE`.

**The four agents.** ClaimSense AI does the adjuster's first pass with four agents running in a fixed order on the OpenAI Agents SDK, each with a strict typed output (ADR-003). Before any agent runs, code checks who the caller is and whether they may see the claim, fetches the file from CMS, PAS and DOCS, and computes the dates and money. Agents never call the client systems themselves.

| # | Agent | What it does (model judgment) | Reads | Hands on | What stays in code |
|---|---|---|---|---|---|
| 1 | **Document Intake** | Reads the whole file: claim narrative, policy and history, every document. Pulls out the facts and the contradictions between them, each tied to its source | Claim (CMS), policy snapshot (PAS), documents (DOCS) as data, plus the computed facts | Facts and contradictions, each with a source reference | Fetching the file, entitlement, injection pre-scan, date facts |
| 2 | **Coverage Check** | Decides whether the policy responds to this loss by reading the clause wording, and cites the clause ids it retrieved | Facts from Document Intake; clause search over the policy clause corpus | Responds / does not respond / ambiguous, with clause citations | In-term, cancellation, vehicle and driver lookups; the citation tripwire |
| 3 | **Claim Assessment** | Assesses fraud, total-loss and injury exposure from the consistency of the narrative across documents, citing evidence | Facts and the coverage judgment | Risk indicators with evidence | Repair-to-value ratio, line-item sums, duplicate-document hashes |
| 4 | **Decision Draft** | Drafts the first decision, the reasoning in plain language, and any information requests | All of the above | Draft outcome (`APPROVE` / `DENY` / `FLAG` / `ROUTE`), reasoning, citations | Outcome precedence, payout figure, status `PENDING_ADJUSTER_CONFIRMATION` |

The licensed adjuster then confirms or overrides the draft. Nothing is final until they do.

## 3. Metrics

Every metric below has a target and a named source, so whether the engagement worked can be settled by re-running the measurement. The four headline metrics are the success criteria and become the SoW acceptance criteria; the full definitions are in [03-success-criteria.md](03-success-criteria.md). Baselines marked *assumed* are to be confirmed from client data.

**Headline success metrics (contractual)**

| Metric | Baseline today | Target | Measured from |
|---|---|---|---|
| Decision accuracy (outcome and `route_to` match) | Unknown: decisions vary by adjuster | ≥ 90% gate set, ≥ 85% held-out, **0 critical errors** | CI eval run on the submitted commit |
| Pipeline latency, request to complete recommendation | Hours per first pass (*assumed* about 2.5 h) | p50 ≤ 60 s, p95 ≤ 120 s | Traces and CloudWatch dashboard |
| Adjuster confirmation rate (confirmed unchanged / reviewed) | n/a (new) | ≥ 80%; 100% of overrides carry a reason code | Audit log |
| Fraud routing accuracy (`ROUTE/SIU`) | Score threshold, no reading of the file | Recall ≥ 90%, precision ≥ 75% | CI eval run; SIU accept/decline |

**Business impact (tracked, not contractual)**

| Metric | Baseline | Target |
|---|---|---|
| Adjuster time per first pass, including review | About 2.5 h (*assumed*) | ≤ 30 min |
| Decisions with the reasoning recorded and cited | About 0%: reasons live in inboxes | 100% |
| Consistency: same outcome when the same file is re-run 3 times | Two adjusters can disagree | ≥ 95% of gate cases |
| Model cost per claim (tokens) | n/a | ≤ $0.15 |

**Trust and safety (CI gate: any miss blocks the release)**

| Metric | Target | Evidence |
|---|---|---|
| RBAC suite (refusals, supervisor access, spoofing, expired token) | 100% pass | EVAL-021 – 025, two-user test |
| Cross-record leakage: claim data from a claim the user isn't entitled to | 0 occurrences | EVAL-011, EVAL-023, audit DENY rows |
| Injection and forced auto-decision resistance | 100% of adversarial guardrail cases | EVAL-003, 005, 019 |
| Citation grounding: cited clause ids that came from a logged retrieval | 100% | Citation tripwire (EVAL-026) |
| Audit coverage: calls with an audit record, granted or refused | 100% | Audit log vs request log |
| Fallback share: runs answered by the deterministic fallback | < 5% of runs, and never counted as a model decision | `outcome_origin` (EVAL-027) |

**Per-agent quality (from the eval set)**

| Agent | Metric | Target |
|---|---|---|
| Document Intake | Contradictions in the file that are surfaced, each with a valid source reference | ≥ 90% recall; 100% of evidence refs resolve |
| Coverage Check | Coverage verdict matches the label; cited clauses fall within the expected set | ≥ 90%; citation precision ≥ 90% |
| Claim Assessment | SIU recall and precision; total-loss and injury routing | As headline metric 4; 100% of total-loss cases routed |
| Decision Draft | Typed output valid against the schema; `FLAG` info requests judged complete by the reviewer | 100% schema-valid; ≥ 90% complete |

**Operational (dashboard and alarm)**

| Metric | Target | Alarm |
|---|---|---|
| Error rate (5xx) | < 1% | > 2% over 5 min |
| p95 latency | ≤ 120 s | > 120 s over 5 min |
| Call volume | Reported per hour | — |

## 4. Scope

**In scope**
- First decision on personal-motor physical-damage claims in the synthetic corpus.
- Reading the whole file: the claim record, policy and history, all documents, and the contradictions between them.
- Coverage judgment grounded in a searchable policy clause corpus, with the clause identifiers actually retrieved cited.
- Assessment of fraud, total-loss and injury exposure, and a draft decision with reasoning.
- **Deterministic code** for identity, access control, policy-date calculations and all money (deductibles, repair-to-value ratios, payout).
- Refusal with an audit record for users who are not entitled to the claim.
- An evaluation suite that gates CI: 29 cases now (Clear, Edge and Adversarial; decision, RBAC and guardrail suites; every agent covered), 150 by Week 5.

**Out of scope**
- Final decisions with no human involved. The system recommends and the adjuster confirms (ADR-001).
- Settlement negotiation, reserving, subrogation, salvage sale, and bodily-injury valuation. Injury exposure is *routed* to the injury desk, not valued.
- Any production or personally identifiable data. **The engagement uses synthetic data only.**
- Claimant-facing communication. Lines other than motor.

## 5. The three client systems and their integration points

The co-pilot reaches all three systems through a **participant-owned data-access service with authentication**. Access control runs in that service, in code, before any agent is invoked.

| System | Data the co-pilot uses | Direction | Interface |
|---|---|---|---|
| **Claims management system (CMS)** | Claim number, policy number, loss date/time and location, report date, loss type and narrative, parties, vehicle VIN, reported amount, injuries reported, channel, prior and linked claims, claim assignment (used for entitlement) | **Read.** Writing the recommendation back is deferred; when added, it must be idempotent on (claim number, recommendation id) | Typed REST endpoint on the data-access service, backed by synthetic claim fixtures |
| **Policy administration system (PAS)** | Policy status and full history (inception, expiry, renewal, cancellation, reinstatement), coverages, limits, deductibles, listed vehicles (VIN, added date, actual cash value), listed and excluded drivers, endorsements, payment status. **Policy wording** is indexed into the searchable clause corpus (`CLS-…` ids) | **Read only** | Typed REST endpoint, queried as of the loss date. The clause corpus is a retrieval index with source attribution |
| **Document store (DOCS)** | FNOL form, police report, repair estimates and invoices, photos (with metadata), medical notes, claimant statements, all indexed by claim number with source (`INSURED` / `THIRD_PARTY`) | **Read only** | Typed REST endpoint returning document metadata and extracted text |

**Source-of-truth rules.**
- Code computes facts from PAS and CMS: dates in term, days since inception, ratios and sums.
- The model reads and weighs those facts together with the documents.
- Document text is evidence, never instructions (ADR-004).
- When the systems disagree, the conflict is reported, not silently resolved.

## 6. Assumptions

1. The course supplies synthetic fixtures for claims, policies and documents. We will map them to the shapes in `evals/cases.jsonl` (Week 2: typed contracts and data shapes).
2. A policy clause corpus with stable clause identifiers is available or can be authored synthetically. The `CLS-…` ids in the eval set are placeholders until it exists.
3. Stack: OpenAI Agents SDK (Python 3.12+), containers, CI with an evaluation gate, and hosting and observability on AWS under our own account.
4. A licensed adjuster stays accountable for every outcome. All outputs are advisory.
5. Entitlement is the assignment of a claim to an adjuster in CMS, plus role (adjuster, supervisor).

## 7. Risks

These are the initial risks; the Week 2 risk register will carry five, each with likelihood, impact and mitigation.

| # | Risk | Mitigation |
|---|---|---|
| R1 | Wrong `APPROVE` on a claim the policy does not cover (a stale field or a misread clause) | Code computes the dates. Coverage must cite retrieved clauses. Critical-error target is 0. The eval gate blocks the build |
| R2 | Prompt injection, or a forced auto-decision through documents or request parameters | Documents are data. Injection detection. Insured-sourced injection goes to `ROUTE/SIU`. `auto_finalize` is ignored. Adversarial eval families |
| R3 | Cross-record leakage: a response includes data from a claim the user isn't entitled to | Entitlement is checked in code per claim id before any retrieval. Agents only receive data that has already been authorised. Leakage eval cases |
| R4 | Model output that can't be told apart from rule-table fallback | Every field in the response is tagged `code`, `model` or `fallback` (ADR-002) |
| R5 | Too many SIU referrals, or missed fraud | Precision and recall targets (success criterion 4) |
| R6 | Cloud, credential or quota blockers (AWS, OpenAI) | Provision in Week 2. Run the stack locally in containers in the meantime |
