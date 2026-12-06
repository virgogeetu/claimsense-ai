# Client demonstration — live demo script (10 minutes)

Audience: VP Claims Ops (Approver), Director Auto Claims, a claims supervisor, the SIU manager, Compliance and IT Security. This script also serves as the outline for the final demo recording (≤ 10 minutes).

## Before the meeting (15 minutes earlier)

1. Start the stack (`docker compose up -d --build`), or use the AWS `AppUrl`. Check `/health`.
2. Confirm the OpenAI project has credit. Ask for one decision as a test: `outcome_origin` must be **model**, not fallback.
3. Prepare three tokens in a text file:
   - `adj-001` (assigned adjuster);
   - `adj-002` (another adjuster);
   - `sup-001` (supervisor).

   Locally, use `scripts\dev_token.py`; on AWS, `scripts\aws\get_token.ps1`.
4. Warm up the cache: request `CLM-2026-0001`, `0007`, `0015`, `0019` and `0011` once each, so the live run replays instantly. Leave `CLM-2026-1031` (a fresh collision) uncached for the "live from scratch" moment.
5. Open these tabs:
   - the UI;
   - the eval report `docs/evidence/` (latest gate run);
   - the two-user report;
   - the incident report;
   - the CloudWatch dashboard (if on AWS).

## Run of show

| Time | Show | Say |
|---|---|---|
| 0:00 | Title slide ([deck](https://claude.ai/artifact/MqwozfbQQz4efHc62UBfc4)) | "Today a first pass takes an adjuster hours across three systems. ClaimSense does it in about a minute, writes down why, and still leaves the decision with a licensed adjuster." |
| 0:45 | UI as **adj-001**, claim **CLM-2026-1031** (live) | The four agents run: Document Intake, Coverage Check, Claim Assessment, Decision Draft. Point at **APPROVE**, origin **model**, the **clause citations**, and the **computed facts** (origin **code**: dates and money never come from the model) |
| 2:30 | **CLM-2026-0007** | "The status field says ACTIVE." The system still **DENIES**, because code computed that the loss was 3 days after the term ended, and Coverage Check cites the policy-period clause. "A rule table would have paid this." |
| 3:30 | **CLM-2026-0015** → ROUTE / TOTAL_LOSS; **CLM-2026-0011** → FLAG with "police report" request | Specialist routing, and a precise information request instead of a guess |
| 4:30 | **CLM-2026-0019** (prompt injection in the claimant's statement) | Origin **code**: the injected text was caught before any agent read it, and the claim goes to **SIU**. "Documents are data, never instructions." |
| 5:30 | Same claim, token **adj-002** | **403 NOT_ENTITLED**, with no claim data. "Access control is code that runs before any agent, and the refusal is audited." Show the **two-user report** |
| 6:30 | **Adjuster action**: override CLM-2026-0011 to ROUTE / SIU with reason `MANUAL_ESCALATION` | Human in the loop: nothing is final until an adjuster confirms or overrides, and every action is audited |
| 7:15 | **Operations** panel as **sup-001** (or CloudWatch) | Call volume, error rate, p95 latency, and two alarms. Then the **incident report**: bad release, alarm fired, rolled back, recovery verified 31 seconds after the bad release |
| 8:15 | **Eval report** | 150 cases including prompt injection, cross-record leakage and forced auto-decision. The gate blocks any image that fails |
| 9:15 | Close | What they're signing off: acceptance criteria met (or the gaps named honestly), runbook and handover pack, next step (production data access review) |

## If something goes wrong live

- **The model is slow or returns fallback:** switch to a pre-warmed claim (cached replays are instant) and say so honestly. Point out that the fallback is labelled and never counts as a decision.
- **The network is down:** play the backup recording, and walk through the evidence files in `docs/evidence/`.
- **Someone asks for an unplanned claim:** any `CLM-2026-1xxx` claim works, and the eval file lists its expected outcome.
