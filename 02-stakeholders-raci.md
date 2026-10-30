# Stakeholder Map & RACI — ClaimSense AI

Client: `[CLIENT]`, a motor insurer (placeholder). Names are TBD and get filled in at Week 1 review. Roles are listed below.

## 1. Key roles

| Role in this engagement | Who (title) | Why they matter |
|---|---|---|
| **Approver** (signs off scope and go-live) | VP, Claims Operations (executive sponsor) | Owns the claims P&L and adjuster workforce. Final go / no-go |
| **Reviewer of co-pilot output** | Auto Claims Supervisors / Senior Adjusters (QA panel) | Grade recommendations in shadow mode, review a weekly sample in pilot, label eval cases |
| **Daily user** | Licensed motor claims adjusters | Use the recommendation on every claim assigned to them and confirm or override it. Accountable for every outcome |
| **Can block rollout** | Chief Compliance Officer & Legal | Unfair-claims-practices, denial-letter and state AI rules. Can veto |
| **Can block rollout** | CISO / IT Security | Approves system access, entitlement rules, and use of OpenAI and AWS. Can veto |
| **Can block rollout** | Claims Ops leadership (VP Claims Ops, Director Auto Claims) | Can halt if quality or productivity drops |
| **Can block rollout** | Model Risk / AI Governance Committee (if the client has one) | Model validation before production use |

## 2. Stakeholder map (influence × interest)

```
                          INTEREST in the co-pilot
                 low                                   high
          ┌──────────────────────────┬──────────────────────────────┐
   high   │ KEEP SATISFIED           │ MANAGE CLOSELY               │
          │ • CISO / IT Security  ⛔ │ • VP Claims Ops (Approver) ⛔│
 INFLUENCE│ • Model Risk / AI Gov ⛔ │ • Compliance & Legal ⛔      │
          │ • Enterprise Architecture│ • Director Auto Claims  ⛔   │
          │                          │ • SIU Manager                │
          ├──────────────────────────┼──────────────────────────────┤
   low    │ MONITOR                  │ KEEP INFORMED                │
          │ • Finance / Actuarial    │ • Desk adjusters (Daily user)│
          │ • Customer Experience    │ • Supervisors (Reviewer)     │
          │                          │ • CMS / PAS / DOCS sys owners│
          └──────────────────────────┴──────────────────────────────┘
   ⛔ = can block rollout
```

The adjusters sit in the low-influence quadrant on paper. In practice their adoption decides whether the project succeeds, so they get a seat in every design review.

## 3. RACI

R = Responsible (does the work) · A = Accountable (one per row, signs off) · C = Consulted · I = Informed

| Activity | VP Claims Ops (Approver) | Dir. Auto Claims (Product owner) | Supervisors (Reviewer) | Adjusters (Daily user) | SIU Manager | Compliance & Legal | CISO / IT Sec | CMS/PAS/DOCS owners | Delivery team (us) |
|---|---|---|---|---|---|---|---|---|---|
| Engagement charter & scope | **A** | R | C | C | C | C | C | I | R |
| Define decision outcomes & precedence | I | **A** | C | C | C | C | — | — | R |
| System access & integration (CMS, PAS, DOCS) | I | C | — | — | — | — | **A** | R | R |
| Data handling (synthetic only), OpenAI & AWS usage approval | I | C | — | — | — | C | **A** | C | R |
| Entitlement rules (who may see which claim) | I | C | C | — | — | C | **A** | C | R |
| Build co-pilot pipeline | I | C | C | C | — | — | C | C | **A**/R |
| Eval set curation & ground-truth labels | I | **A** | R | C | C (SIU cases) | C | — | — | R |
| Fraud / SIU routing thresholds | I | C | C | — | **A** | C | — | — | R |
| Review co-pilot output (shadow & pilot) | I | **A** | R | C | C | I | — | — | R |
| Denial wording & regulatory review | I | C | C | — | — | **A**/R | — | — | C |
| Security & model-risk review | I | I | — | — | — | C | **A**/R | C | C |
| First decision on each claim (production) | I | **A** | C | R | C | — | — | — | — |
| Go / no-go for rollout | **A** | R | C | C | C | C (veto) | C (veto) | I | R |
| Incident response (bad recommendation, injection or leakage detected) | I | **A** | R | R | C | C | R | C | R |
