# Pricing Model — ClaimSense AI pilot

Milestone 2 · v0.1 · 2026-10-31. Method: cost first, then price; the price must clear the cost.

## 1. Estimate — cost basis

Days: **low** = bottom of range; **expected** = midpoint × risk; **high** = top of range × risk.

| Milestone item | M | T-shirt | Day range | Risk × | Why that risk | Days (low / exp / high) |
|---|---|---|---|---|---|---|
| Discovery & scoping (done) | M1 | S | 3–5 | 1.0 | Complete | 3 / 4.0 / 5.0 |
| SoW, architecture, contracts, synthetic data, AWS provisioning | M2 | M | 8–12 | 1.2 | Account and quota setup | 8 / 12.0 / 14.4 |
| Four-agent pipeline, strict typed outputs | M3 | M | 8–12 | 1.3 | Model behaviour on adversarial cases | 8 / 13.0 / 15.6 |
| Clause corpus + retrieval with citations | M3 | S | 3–5 | 1.3 | Citation grounding quality | 3 / 5.2 / 6.5 |
| Containers + CI evaluation gate | M3 | S | 3–5 | 1.2 | Gate needs the model running in CI | 3 / 4.8 / 6.0 |
| Governed MCP door: OBO, RBAC, audit, two-user test | M4 | L | 15–25 | 1.5 | Security review, the most rework-prone box | 15 / 30.0 / 37.5 |
| Eval suite to 150 incl. adversarial families | M5 | M | 8–12 | 1.3 | Labels need SME and SIU review | 8 / 13.0 / 15.6 |
| Dashboard + alarm, incident drill, runbook, handover, demo | M5 | M | 8–12 | 1.2 | Drill needs a deployed stack | 8 / 12.0 / 14.4 |
| **Total** | | | | | | **56 / 94.0 / 115.0** |

**Blended cost day-rate:** $1,200 (loaded engineer cost, assumed).
**Estimated cost (low / expected / high):** $67,200 / $112,800 / $138,000.
**Staffing:** 94 expected days in 5 calendar weeks means about 4 people: a lead FDE, two FDEs and an eval/platform engineer.

**What moves us to the top of the range:** the security review reopens the MCP door design; the eval gate is flaky with the model required; label disagreements with SIU.
**Bottom of the range:** the course fixtures map cleanly onto our contracts; IT Security accepts the OBO design at the first review.

## 2. Access-politics buffer
The pilot runs on synthetic data, so the usual 8–12 weeks of production-data politics fall *after* this SoW. The access risk inside the five weeks is narrower: CISO sign-off on the data annex, approval of OpenAI as a subprocessor, and AWS and OpenAI quota.

**Buffer: 10 engineer-days ($12,000).** That covers one lead FDE for two weeks of reviews, rework and standby. It's priced into the floor, not billed separately.

## 3. The three pricing models

| Model | You bill on | Risk sits with | When to pick it |
|---|---|---|---|
| T&M with a cap | Hours, ceiling-bounded | Shared | Scope still fuzzy |
| Fixed-price | A scoped deliverable | Vendor | Discovery was strong |
| Outcome-based | A business result | Shared, results-linked | The result is clean and measurable |

## 4. Price the pilot — three ways
Assumed bill rate: $2,200/day.

| Model | Number | Notes |
|---|---|---|
| T&M-cap | $206,800, capped at $253,000 | $2,200 × 94 expected days, capped at 115 days |
| Fixed-price | $235,000 | One number for M2–M5. Vendor eats any overrun up to the high estimate |
| Outcome-based | $100,000 base + 3 × $50,000 | A bonus per acceptance gate met; too much variance for a first pilot |
| **Fixed floor + outcome bonus** | **$195,000 + up to $60,000** | **Recommended.** Bonus of $20,000 per gate met on the held-out set (a/b/c below) |

**Bonus gates** are counted by the CI run on the final tag plus the client-owned audit log. Neither party controls the count alone.
- (a) Accuracy ≥ 85% held-out with 0 critical errors.
- (b) SIU recall ≥ 90% and precision ≥ 75%.
- (c) p95 ≤ 120 s and confirmation rate ≥ 80%.

**Run costs, passed through at cost:**
- **Tokens:** about 31k input and 4k output per claim across four agents. At assumed list prices ($2.00 / $8.00 per million input/output tokens for a frontier model) that's about $0.094 per claim, or about $0.019 on a mini-class model.
- **Eval runs:** about 4,500 pipeline runs (150 cases × about 30 CI runs), so about $425.
- **AWS pilot environment:** about $150/month (Fargate ×3, ALB, RDS t4g.micro, CloudWatch, Secrets Manager, ECR, S3/CloudFront).
- **Total:** ≤ $1,000 for the pilot. Verify token prices against OpenAI's pricing page at signing.

## 5. Recommendation
**Chosen model: fixed floor + outcome bonus.**
- Procurement gets a ceiling ($255,000) and a fixed floor they can budget.
- The board gets an alignment story: a quarter of the upside is paid only if the system meets the client's own acceptance gates on claims it wasn't tuned on.
- The floor protects the vendor while the CISO review and subprocessor approval resolve.

**Why not pure outcome pricing?** On synthetic data there's no business outcome yet (dollars saved, claims closed) that both sides can count. Outcome pricing belongs in the production expansion.

**Indicative expansion, not in this SoW:** a per-claim fee for each first decision delivered, plus run costs at cost. Value anchor:
- Assume 48,000 motor claims/year and a first pass that drops from 2.5 h to 0.5 h of adjuster review.
- At a $55/h loaded adjuster cost that's about $5.3M/year of adjuster capacity freed.
- These assumptions get validated with Claims Ops before any expansion quote.

## 6. Margin check

| Case | Price | − Cost | − Buffer | = Margin | Margin % |
|---|---|---|---|---|---|
| Expected cost, floor only | $195,000 | $112,800 | $12,000 | **$70,200** | 36% |
| Expected cost, full bonus | $255,000 | $112,800 | $12,000 | **$130,200** | 51% |
| High cost, floor only | $195,000 | $138,000 | $12,000 | **$45,000** | 23% |

**Revenue per engineer.**
- 94 days is about 18.8 engineer-weeks. Annualised over 46 working weeks, the floor is about $477k per engineer-year and floor plus full bonus is about $624k.
- The floor alone sits below the $0.6–1.0M benchmark. That's acceptable for a land-and-expand pilot priced to survive the access fight, but only if the expansion is priced on volume.
- If the client pushes the floor below about $165,000, the high-cost case ($138,000 + $12,000 buffer) stops clearing a 10% minimum margin. At that point we cut scope (for example, drop the injury route and keep fraud and total loss) rather than discount.
