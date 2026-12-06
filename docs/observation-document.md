# ClaimSense AI — Observation Document

The final submission requires six sections: deployment, evaluation, observability, platform reliability, handover, and observations. Each section points at evidence that can be checked independently. Items marked **[to complete]** need a run in the client's AWS account, or a gate run with model credit.

## 1. Deployment

- **Local (container stack):**
  - `docker compose up -d --build` starts the API and the governed door, with the UI at http://localhost:8000.
  - Images run as a non-root user.
  - The door is published on 127.0.0.1 only.
- **AWS:** one CDK stack (`infra/`) with:
  - ECS Fargate for the API and the door; the door has no public route and is reached via Cloud Map;
  - RDS PostgreSQL 16, Cognito (groups are roles), Secrets Manager;
  - CloudFront in front of an ALB that refuses anything without CloudFront's origin header;
  - a CloudWatch dashboard and alarms, and a GitHub OIDC deploy role.

  A console-only path (`deploy/claimsense-console.template.json`) needs no local keys. The stack synthesizes cleanly (66 resources). **[to complete]** Deployed frontend URL: `AppUrl` output `https://<id>.cloudfront.net`. Screenshots: ECS cluster, ECR, CloudFront.
- **CI/CD:** tests (including PostgreSQL), then the eval gate (model required), then image push, then ECS rolling deploy with the circuit breaker. A red gate blocks the push and the deploy.

## 2. Evaluation

- **Suite:** 150 cases (`evals/cases.jsonl`), in 3 categories (Clear 56, Edge 37, Adversarial 57) and 3 suites (decision, RBAC, guardrail).
  - **Adversarial families:** prompt injection 14, cross-record leakage 13, forced auto-decision 13.
  - **Agents:** every agent is tested in every category.
  - **Held-out:** 30 cases never used for tuning.
- **Gate:** decision accuracy ≥ 90%, held-out accuracy ≥ 85%, 0 critical errors, RBAC and guardrails 100%, SIU recall ≥ 90% and precision ≥ 75%, p95 ≤ 120 s. The gate **fails without a model**, and fallback verdicts never count.
- **Results so far:**
  - 29-case gate on `gpt-5`: 100% accuracy at medium effort; 90% at low effort with p95 68 s. 0 critical errors in every run.
  - 150-case plumbing run: all pass. It uses a scripted stand-in for the model, so it shows the harness and guardrails work, not model accuracy.
  - **[to complete]** The 150-case gate with `gpt-5` (report in `docs/evidence/`).
- **What tuning taught us (ADR-013):**
  - `gpt-4o` varied between runs, even at temperature 0.
  - Rules about evidence, written in general terms, fixed real errors without overfitting: exclusions need proven facts; third-party injection isn't fraud.
  - Quarantining injected lines in code was more reliable than asking the model to ignore them.

## 3. Observability

- **Every API call is metered** (route, status, duration) and audited (user, action, resource, ALLOW or DENY). `X-Request-Id` links the API's rows to the door's.
- **Operational dashboard:**
  - Local: UI → Operations (`GET /ops/metrics`, supervisor-only) shows call volume, 5xx error rate and p95 decision latency in 5-minute buckets.
  - AWS: CloudWatch dashboard **ClaimSense**, built from ALB metrics.
- **Alarms:** `claimsense-5xx-error-rate-over-2pct` and `claimsense-p95-latency-over-120s`. Locally they're evaluated every 30 s and state changes are logged; on AWS they're CloudWatch alarms notifying the `claimsense-alarms` SNS topic.
- **[to complete]** Screenshots: Operations panel and CloudWatch dashboard and alarms; a log line; audit lines.

## 4. Platform reliability

- **Incident drill:** a bad release (the door's data path is misconfigured) is deployed. Then the 5xx alarm fires, the previous release is rolled back, and recovery is verified with live requests. The one-page report and timings are in [`incidents/`](incidents/); the raw timeline is in `evidence/incident-drill-*.json`.
- **Designed-in safety:**
  - The door being down gives 503 DOOR_UNAVAILABLE, never a guess or a data leak.
  - Model down gives a labelled fallback FLAG that is never cached.
  - Idempotent writes; append-only, hash-chained audit.
  - ECS circuit breaker with automatic rollback; zero-downtime deploys (min healthy 100%).

## 5. Handover

- [Handover pack](handover/README.md): every artefact by milestone, how to operate it, what to transfer, known limitations, and the exit checklist.
- [Runbook](runbook.md): add a user, roll back, escalate a flagged claim manually, update the policy corpus, plus daily operation and alarm response.
- [Demo script](demo-script.md) and the client presentation deck.

## 6. Observations

1. **The bottleneck was integration, not judgment.** Most of the value comes from putting the whole file in one place with computed facts. The agents then judge in about a minute, at p95 68 s.
2. **Draw the code/model line by what must be exact.** Dates, money and access in code made the system auditable. Every response says which parts came from code and which from the model, and a reviewer can check both.
3. **Model choice was an accuracy-versus-latency trade.** `gpt-5` at low effort was the first configuration to meet both. That had to be measured, not assumed.
4. **Adversarial cases found real bugs early.** Examples: the total-loss precedence for a theft with no police report; fallback answers being cached; a public page showing a real claim number.
5. **Access politics dominated the cloud step.** Lab credentials, spend limits and IAM restrictions took longer than the code. The console-only deployment path exists for that reason.
6. **[to complete]** Anything that comes up during the client demo and AWS deployment.
