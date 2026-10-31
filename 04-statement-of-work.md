# Statement of Work — ClaimSense AI

**Vendor:** `[VENDOR]` (forward-deployed engineering team) · **Client:** ClaimSense AI, motor insurer · **Engagement:** ClaimSense AI — claims adjudication co-pilot, five-week pilot · **Version / Date:** v0.1 / 2026-10-31

## 1. Background & objectives
Licensed adjusters do every first pass by hand across three systems that don't talk to each other: claims management (CMS), policy administration (PAS) and the document store (DOCS). The adjuster is the integration layer, so each claim waits hours for one person to gather, re-key and cross-check the file. Two adjusters can reach different decisions on the same file, the reasoning isn't recorded, and fraud referral fires on a score rather than a reading of the file. The client needs the first pass done in **minutes, with the reasoning recorded and a licensed adjuster accountable for every outcome**.

## 2. Scope of work & deliverables
| Deliverable | Description | Milestone |
|---|---|---|
| Discovery pack | Charter, RACI, success criteria, DECISIONS.md, 29 eval cases (Clear / Edge / Adversarial) | M1 (done) |
| Design pack | This SoW, architecture, pricing, risk register, typed contracts, synthetic data, AWS account provisioned | M2 |
| Four-agent pipeline | Document Intake, Coverage Check, Claim Assessment and Decision Draft on the OpenAI Agents SDK with strict typed outputs; coverage cites retrieved clause ids; all four outcomes; model output distinguishable from fallback | M3 |
| Containers + CI gate | Stack starts with one command; a failing eval gate blocks the image push | M3 |
| Governed access | MCP door with OBO identity, RBAC on every route before any agent, audit record for every call, two-user test evidenced | M4 |
| Proof & handover | 150-case eval suite with adversarial families; dashboard with alarm; incident drill and report; runbook (4 procedures); client demo; handover pack | M5 |

## 3. Acceptance criteria (= the M1 success criteria)
| Criterion | Metric | Threshold | Population |
|---|---|---|---|
| Decision accuracy | Outcome and `route_to` match the expected value; zero `APPROVE` where `DENY` or `ROUTE/SIU` is expected | ≥ 90% gate set, ≥ 85% held-out; **0 critical errors** | 150-case gate set + ≥ 30 held-out cases, CI run on the final tag |
| Pipeline latency | Authenticated request to complete response | p50 ≤ 60 s, p95 ≤ 120 s | Gate set at concurrency 5 on the deployed stack |
| Adjuster confirmation | Recommendations confirmed unchanged / reviewed | ≥ 80%; 100% of overrides carry a reason code | ≥ 50 held-out recommendations, read from the audit log |
| Fraud routing | SIU recall / SIU precision | ≥ 90% / ≥ 75% | Expected `ROUTE/SIU` cases in gate + held-out sets |
| Entitlement | Unassigned user gets no claim data; the refusal is audited | 100% | Two-user test + leakage eval family |

The system must also meet the five brief acceptance criteria: a decision on any claim; refusal on entitlement; attribution within a response; reproducible evidence; and operability without the author. Each must be demonstrable by a first-time user.

## 4. Out of scope
- Final decisions without a human, and any write to production systems.
- Settlement, reserving, subrogation, salvage and bodily-injury valuation. Injury exposure is routed, not valued.
- Production or personally identifiable data. Other lines of business. Claimant-facing messages.
- Integration with the client's real CMS, PAS or DOCS (synthetic adapters only in this pilot).

## 5. Timeline & milestones
| Milestone | Target date* | Sign-off |
|---|---|---|
| M1 — Discovery & scoping | 2026-10-30 | Director Auto Claims |
| M2 — SoW, pricing, architecture | 2026-11-06 | VP Claims Ops (Approver); CISO reviews the data annex |
| Checkpoint submission | before the Week 3 session | — |
| M3 — Production agents in CI | 2026-11-13 | Director Auto Claims |
| M4 — Integration & access control | 2026-11-20 | CISO / IT Security |
| M5 — Evaluation, ops & handover | 2026-11-27 | VP Claims Ops; Compliance & Legal |

*Assumes Week 2 starts 2026-11-02. Re-baseline to the cohort calendar.

## 6. Pricing & payment
**Pricing model:** fixed-price floor + outcome bonus (see [06-pricing-model.md](06-pricing-model.md)).

| Item | Basis | Amount |
|---|---|---|
| Pilot fee (floor) | Fixed, for M2–M5 deliverables | $195,000 |
| Outcome bonus | 3 × $20,000, one per acceptance gate met on the held-out set: (a) accuracy and 0 critical errors; (b) SIU recall and precision; (c) latency and confirmation rate | up to $60,000 |
| Run costs | OpenAI tokens and AWS, passed through at cost | est. ≤ $1,000 for the pilot |

**Payment schedule:** 30% on M2 sign-off, 40% on M4 sign-off, 30% on M5 acceptance. Any bonus is invoiced with the M5 payment, based on the CI run on the final tag.

## 7. IP & licensing
| Artifact class | Owner |
|---|---|
| Client-specific code, agent definitions, prompts, typed contracts, eval cases, runbook | Client, on payment |
| Vendor's pre-existing tooling and libraries (eval harness, MCP scaffolding) | Vendor; perpetual royalty-free licence to the client for use with this system |
| Fine-tunes / weights | None created. No client data is used to train any model |
| Embeddings / derived data (clause index, traces) | Client. Deleted from vendor-controlled stores at exit |
| Synthetic data | Client |

## 8. Data annex
| Data | Where it lives | Retention | Deletion | Subprocessors |
|---|---|---|---|---|
| Synthetic claims, policies, documents | RDS + S3, single AWS region (client-designated) | Engagement + 30 days | Stack teardown; S3 and RDS deletion evidenced | AWS |
| Policy clause corpus + embeddings | RDS (pgvector) | Engagement + 30 days | As above | AWS, OpenAI (embedding calls) |
| Prompts and model I/O | In transit to the OpenAI API; traces in CloudWatch | Logs 30 days | Log group deletion | OpenAI (API; no training on API data under its API terms, to be confirmed by IT Security), AWS |
| Audit log | RDS, append-only | Export to client at M5; then 30 days | After the client confirms export | AWS |

## 9. Security & compliance
Synthetic data only until the controls review passes. The pipeline acts under the adjuster's identity using a short-lived on-behalf-of token. Access scope is enforced in the MCP door and API (RBAC on claim assignment), never in the model. Every call, granted or refused, is audited with the acting identity, action and resource. Secrets live in Secrets Manager; CI uses OIDC with no long-lived keys. Security questionnaire answers: [09-security-questionnaire.md](09-security-questionnaire.md).

## 10. Change control
Change requests go in writing to the vendor engagement lead. Within 2 business days the vendor returns an impact note covering days (T-shirt size × risk), price, timeline and acceptance criteria. No work starts until the Product owner and the Approver sign it. Changes under 2 days are absorbed up to a 5-day total. Acceptance thresholds change only by signed change request.

## 11. Assumptions & dependencies
- **Access is the longest pole.** The CISO controls review and approval of OpenAI as a subprocessor are needed by M2 sign-off. Each week of delay moves M3–M5 by one week (see risk R1).
- AWS account and OpenAI API key with sufficient quota are available by 2026-11-04.
- The client provides an SME (claims supervisor) 2 h/week for label review, and an SIU contact for fraud labels.
- The course-supplied synthetic fixtures are mapped onto our contracts. Clause wording is synthetic until the client supplies a policy form.

## 12. Exit & offboarding
At exit or termination the vendor:
- delivers the repository at the final tag, the runbook, the audit-log export and the handover pack;
- revokes its own IAM roles and Cognito users;
- deletes the S3 buckets, RDS instance, ECR images and log groups in the engagement AWS account and gives the client a deletion record (resource list plus CloudTrail events).

The client keeps all client-owned artifacts (§7) and a licence to the vendor tooling.

## 13. Signatures
Vendor: `[name / title / date]`  Client: `[name / title / date]`
