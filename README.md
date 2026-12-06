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

## Milestone 3 — Production agents and platform engineering (Week 3)

| # | Deliverable | Where |
|---|---|---|
| 1 | Four agents on the OpenAI Agents SDK with strict typed outputs (Document Intake, Coverage Check, Claim Assessment, Decision Draft) | [src/claimsense/agentset.py](src/claimsense/agentset.py) |
| 2 | Container build and local orchestration; one command starts the stack | [Dockerfile](Dockerfile) · [docker-compose.yml](docker-compose.yml) |
| 3 | Retrieval over the policy corpus; coverage cites only clause ids a logged retrieval returned (citation tripwire) | [src/claimsense/retrieval.py](src/claimsense/retrieval.py) · [door/app.py](src/claimsense/door/app.py) · [pipeline.py](src/claimsense/pipeline.py) |
| 4 | CI where a failing eval gate blocks the image push | [.github/workflows/ci.yml](.github/workflows/ci.yml) · [evals/run_eval.py](evals/run_eval.py) |
| 5 | All four outcomes; model verdicts distinguishable from code guardrails and the fallback (`outcome_origin` plus `origin` on every judgment) | [src/claimsense/pipeline.py](src/claimsense/pipeline.py) · [tests/test_api.py](tests/test_api.py) |
| — | Decisions ADR-005a, ADR-011, ADR-012 | [DECISIONS.md](DECISIONS.md) |

### Run it

```bash
docker compose up --build
```

Open http://localhost:8000, then paste a dev token for the user you want to act as:

```bash
python scripts/dev_token.py adj-001
```

Without Docker (Windows, two terminals; no venv activation needed; the API reads `OPENAI_API_KEY` from `.env`):

```powershell
powershell -ExecutionPolicy Bypass -File scripts
un_local.ps1 door
```

```powershell
powershell -ExecutionPolicy Bypass -File scripts
un_local.ps1 api
```

Without `OPENAI_API_KEY` in your environment or a `.env` file, the stack still runs, but every recommendation comes from the labelled fallback (`FLAG`, origin `fallback`).

### Test and evaluate

```bash
pip install -e ".[dev]"
```

```bash
pytest -q
```

```bash
python evals/run_eval.py --runner scripted --smoke
```

```bash
python evals/run_eval.py
```

The last command is the real gate. It needs `OPENAI_API_KEY`, and its report lands in `evals/reports/latest.md`.

### How a request flows

1. **API** (code) verifies the user token, rejects unknown body fields, and asks the **door** whether the user is entitled to the claim. A refusal returns no claim data, runs no agent, and is audited.
2. The API mints a 5-minute **OBO token** scoped to that one claim. Through the door it fetches the claim (CMS), the policy as of the loss date (PAS), prior claims and documents (DOCS). The door redacts PII, flags injection and audits every call.
3. **Code** computes the facts: term, cancellation, listing, exclusions, deductible, repair-to-value ratio, line-item gaps and duplicate documents.
4. Four agents run in order. **Coverage Check** searches the clause corpus through the door and cites `clause_id` + `retrieval_id`.
5. **Code** applies the citation tripwire, the guardrails and outcome precedence, and stores the recommendation as `PENDING_ADJUSTER_CONFIRMATION`. The adjuster confirms or overrides it, idempotently.

## Milestone 4 — APIs, MCP servers and RBAC (Week 4)

| # | Deliverable | Where |
|---|---|---|
| 1 | Data-access boundary deployed and callable: the door serves typed HTTP tools and an **MCP endpoint** (`/mcp`) from the container stack | [src/claimsense/door/app.py](src/claimsense/door/app.py) · [tests/test_door_mcp.py](tests/test_door_mcp.py) |
| 2 | Authorisation on every route; no valid token means 401, audited. Public: only `GET /health` and the static UI shell | API and door middleware · [tests/test_trust_boundary.py](tests/test_trust_boundary.py) (walks every route) |
| 3 | Access control in code before any agent (entitlement at the door's `access.check`, before any data read) | [src/claimsense/api/app.py](src/claimsense/api/app.py) · `test_access_control_runs_before_any_agent_and_before_any_data_read` |
| 4 | Two-user test recorded: both requests and both responses on the same claim, plus the same pair over MCP | [docs/evidence/two-user-test-2026-11-19.md](docs/evidence/two-user-test-2026-11-19.md) · [scripts/two_user_test.py](scripts/two_user_test.py) |
| 5 | An audit record for every call, granted or denied, with user, action and resource; `X-Request-Id` links API and door rows; supervisor-only export | `GET /audit` · `test_every_call_writes_exactly_one_api_audit_row` |
| — | Decision ADR-014 | [DECISIONS.md](DECISIONS.md) |

Re-record the two-user test against a running stack:

```bash
python scripts/two_user_test.py --api http://localhost:8000 --door http://127.0.0.1:8001
```

In the recorded run the assigned adjuster's response is the labelled fallback (`FLAG`, origin `fallback`): the OpenAI project was over its spend limit at the time. Access control doesn't depend on the model, so the test is unaffected.

## AWS deployment

The whole stack is defined as code in [`infra/`](infra/) (AWS CDK, Python): ECS Fargate, RDS PostgreSQL, Cognito, CloudFront, CloudWatch, and a GitHub OIDC deploy role. Step-by-step onboarding, costs and teardown: [docs/10-aws-onboarding.md](docs/10-aws-onboarding.md). Without CloudFormation at all (one EC2 instance, about $20/month): [docs/12-aws-ec2-deployment.md](docs/12-aws-ec2-deployment.md). Prefer clicking through the AWS console with no local access keys? Use [docs/11-aws-console-deployment.md](docs/11-aws-console-deployment.md) and [deploy/claimsense-console.template.json](deploy/claimsense-console.template.json). Helper scripts are in `scripts/aws/`. The decision is recorded as ADR-015.

## Milestone 5 — Evals, observability, platform reliability and handover (Week 5)

| # | Deliverable | Where |
|---|---|---|
| 1 | Evaluation suite of **150 cases**: prompt injection (14), cross-record leakage (13), forced auto-decision (13), 30 held out; the gate requires the model | [evals/README.md](evals/README.md) · [evals/generated_cases.py](evals/generated_cases.py) · `python evals/run_eval.py` |
| 2 | Operational dashboard (call volume, 5xx error rate, p95 latency) with two alarms | UI → **Operations** (`GET /ops/metrics`, supervisors) · [src/claimsense/ops.py](src/claimsense/ops.py) · CloudWatch dashboard and alarms on AWS (`infra/`) |
| 3 | Incident drill: bad release, alarm, rollback, verified recovery (**31 s**), one-page report | [docs/incidents/INC-20261206-drill.md](docs/incidents/INC-20261206-drill.md) · [scripts/incident_drill.py](scripts/incident_drill.py) |
| 4 | Runbook: add a user, roll back, escalate a flagged claim, update the policy corpus | [docs/runbook.md](docs/runbook.md) |
| 5 | Client presentation with a live demonstration | [docs/demo-script.md](docs/demo-script.md) · [presentation deck](https://claude.ai/artifact/MqwozfbQQz4efHc62UBfc4) |
| 6 | Handover pack and observation document | [docs/handover/README.md](docs/handover/README.md) · [docs/observation-document.md](docs/observation-document.md) |
| — | Decision ADR-016 | [DECISIONS.md](DECISIONS.md) |
