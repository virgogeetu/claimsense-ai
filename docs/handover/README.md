# ClaimSense AI — Handover Pack

Everything a new owner needs to understand, operate, update and recover ClaimSense AI, in one place. Start with **What it is**, then the **runbook**.

- **Repository:** https://github.com/virgogeetu/claimsense-ai (private)
- **Client:** ClaimSense AI, a motor insurer
- **Data:** synthetic only

## What it is (one paragraph)

ClaimSense is a claims adjudication co-pilot for a motor insurer. For a claim, it reads the file across the claims management system (CMS), policy administration (PAS) and the document store (DOCS). It returns a first decision (`APPROVE`, `DENY`, `FLAG` or `ROUTE` to SIU, total loss or injury), the reasoning, and citations to the evidence and policy clauses.
- **Four agents** (OpenAI Agents SDK, strict typed outputs) do the judgment: Document Intake, Coverage Check, Claim Assessment, Decision Draft.
- **Deterministic code** does identity, access control, dates and money, and applies the outcome rules.
- **A licensed adjuster** confirms or overrides every outcome; nothing is final without them.

## Engagement artefacts by milestone

| Milestone | Artefact | Where |
|---|---|---|
| **1 Discovery** | Engagement charter (problem, scope, systems, four agents, metrics) | [01-engagement-charter.md](../../01-engagement-charter.md) |
| | Stakeholder map and RACI | [02-stakeholders-raci.md](../../02-stakeholders-raci.md) |
| | Success criteria (four, quantified) | [03-success-criteria.md](../../03-success-criteria.md) |
| | Architecture decision log (ADR-001 to ADR-016) | [DECISIONS.md](../../DECISIONS.md) |
| **2 Design** | Statement of work | [04-statement-of-work.md](../../04-statement-of-work.md) |
| | Architecture: labelled data flows, code/model boundary | [05-architecture.md](../../05-architecture.md) |
| | Pricing model | [06-pricing-model.md](../../06-pricing-model.md) |
| | Risk register | [07-risk-register.md](../../07-risk-register.md) |
| | Typed contracts, idempotency, synthetic data shapes | [08-contracts-and-data.md](../../08-contracts-and-data.md) · `src/claimsense/contracts/` · `schemas/` · `data/synthetic/` |
| | Security questionnaire answers | [09-security-questionnaire.md](../../09-security-questionnaire.md) |
| **3 Build** | Four agents, retrieval with cited clauses, guardrails | `src/claimsense/agentset.py`, `pipeline.py`, `retrieval.py`, `guardrails.py` |
| | Containers, one-command start | `Dockerfile`, `docker-compose.yml` |
| | CI with the eval gate blocking the image push | `.github/workflows/ci.yml` |
| **4 Trust boundary** | Governed door (HTTP + MCP), route guards, audit per call | `src/claimsense/door/app.py`, `src/claimsense/api/app.py` |
| | Two-user test, recorded | [evidence/two-user-test-2026-11-19.md](../evidence/two-user-test-2026-11-19.md) |
| **5 Prove and hand over** | Evaluation suite (150 cases, adversarial families, held-out set) | [evals/README.md](../../evals/README.md) · `evals/cases.jsonl` |
| | Gate reports | [evidence/](../evidence/) (`eval-gate-*.md`) |
| | Operational dashboard and alarms | UI → **Operations** (`GET /ops/metrics`); CloudWatch dashboard **ClaimSense** on AWS |
| | Incident drill and report | [incidents/](../incidents/) · [evidence/incident-drill-*.json](../evidence/) |
| | Runbook (four procedures) | [runbook.md](../runbook.md) |
| | Client presentation and demo script | [demo-script.md](../demo-script.md) · [presentation deck](https://claude.ai/artifact/MqwozfbQQz4efHc62UBfc4) (private until shared) |
| | Observation document (final submission) | [observation-document.md](../observation-document.md) |
| **Cloud** | AWS infrastructure as code | `infra/` (CDK) · [10-aws-onboarding.md](../10-aws-onboarding.md) |
| | Console-only deployment | `deploy/claimsense-console.template.json` · [11-aws-console-deployment.md](../11-aws-console-deployment.md) |

## Operating it

| Task | How |
|---|---|
| Start or stop locally | `docker compose up -d --build` / `docker compose down` → http://localhost:8000 |
| Get a token | Local: `python scripts/dev_token.py adj-001`. AWS: `scripts/aws/get_token.ps1` |
| Check health | `GET /health`; UI → Operations as `sup-001` |
| Add a user, roll back, escalate a claim, update the policy corpus | [runbook.md](../runbook.md), procedures 1–4 |
| Run the tests | `pytest -q` (Postgres tests run when `CLAIMSENSE_TEST_DATABASE_URL` is set) |
| Run the eval gate | `python evals/run_eval.py` (needs `OPENAI_API_KEY` with credit) |
| Re-record the two-user test | `python scripts/two_user_test.py --api <url> --door <url or none>` |
| Re-run the incident drill | `python scripts/incident_drill.py` |

## Accounts, secrets and access to transfer

| Item | Owner after handover | Notes |
|---|---|---|
| GitHub repo `virgogeetu/claimsense-ai` | Client | Transfer ownership, or add client admins. Actions secret `OPENAI_API_KEY`; variables `AWS_ROLE_ARN`, `AWS_REGION`, `ECS_CLUSTER` |
| OpenAI project and key | Client | **Set a spend limit that fits the eval cadence.** A 150-case `gpt-5` gate run costs noticeably more than single claims |
| AWS account (CDK stack `ClaimSense`) | Client | Secrets live in Secrets Manager (`claimsense/*`). Remove the vendor's IAM users and access keys at exit |
| Cognito users | Client | Synthetic users `adj-001`, `adj-002`, `sup-001` exist for testing. Remove them before any real use |

## Known limitations and open items

1. **Synthetic data only.** Production access needs the CISO controls review (SoW §9). OCR quality on real scans is untested.
2. **The eval gate needs OpenAI credit.** CI fails at the gate when the key is missing or over its limit. That blocks a release safely, but it does block it. The 150-case gate result is in `docs/evidence/` once it has been run with the model.
3. **Latency vs reasoning effort (ADR-013).** `gpt-5` at low effort meets p95 ≤ 120 s. Higher effort is more consistent but slower.
4. **A few cases are borderline** (one-day date mismatches, a statement that mentions another claim). Watch them in the per-case report after any prompt change.
5. **AWS deployment is defined and synthesizes cleanly** (`infra/`, `deploy/`), but its evidence depends on the deploy in the client's own account. See the guides.
6. **OBO tokens use an HS256 secret from Secrets Manager**, not KMS asymmetric signing (ADR-015). It's adequate for the pilot; revisit for production.

## Exit checklist (SoW §12)

- [ ] Repository transferred, or client admins added; vendor access removed
- [ ] Audit log exported (`GET /audit` as a supervisor, or a Postgres dump) and handed to the client
- [ ] AWS: vendor IAM users and keys deleted; `cdk destroy` or kept running as agreed; RDS snapshot retained or deleted as agreed
- [ ] OpenAI: key rotated, or the project transferred
- [ ] Deletion record (resource list before and after, and CloudTrail events) signed by both parties
