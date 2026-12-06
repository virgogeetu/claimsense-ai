# ClaimSense AI — Operations Runbook

For whoever runs ClaimSense after handover. Each procedure has steps for the **local stack** (Docker Compose on one machine) and for **AWS** (the CDK or console deployment). Commands are PowerShell, run from the repository root unless a step says otherwise.

| | Local | AWS |
|---|---|---|
| App URL | http://localhost:8000 | `AppUrl` stack output (`https://xxxx.cloudfront.net`) |
| Users and tokens | `scripts\dev_token.py <user>` (8 h) | Cognito; `scripts\aws\get_token.ps1` or CloudShell (1 h) |
| Logs | `docker compose logs api door` | CloudWatch log groups `/claimsense/api`, `/claimsense/door` |
| Dashboard | UI page → **Operations** (as `sup-001`) | CloudWatch dashboard **ClaimSense** |
| Alarms | `claimsense-p95-latency-over-120s` and `claimsense-5xx-error-rate-over-2pct`. Shown on the Operations panel and logged as `ALARM ... -> ALARM` | Same two CloudWatch alarms, notified through SNS topic `claimsense-alarms` |
| Audit trail | `GET /audit` as a supervisor | Same |

---

## 0. Daily operation

**Start the local stack:**

```powershell
docker compose up -d --build
```

**Check it:**

```powershell
Invoke-RestMethod http://localhost:8000/health
```

**Stop it:**

```powershell
docker compose down
```

**Look at health.** Sign in to the UI as `sup-001` and click **Load operations dashboard**. Both alarms should read **OK**.

**When an alarm fires:**

| Alarm | First look | Usual cause | Action |
|---|---|---|---|
| 5xx error rate > 2% | API log lines with `503` or `door unavailable`; door container or task status | Door down, bad release, or database unreachable | If it started right after a deploy, **roll back** (procedure 2). Otherwise restart the door, then check its logs |
| p95 latency > 120 s | Dashboard p95 trend; OpenAI status | Model slow or rate-limited | Lower the reasoning effort (`CLAIMSENSE_REASONING_EFFORT`), or reduce load. Adjusters can still decide manually (procedure 3) |
| Everything returns `FLAG` with origin `fallback` | API log `model stage failed` | OpenAI key missing or invalid, or the project's spend limit reached | Fix the key or limit. Fallback answers are never cached, so claims re-run once the model is back |

Record every real incident with the template in [`incidents/`](incidents/). The drill report shows the format.

---

## 1. Add a user

A user needs an **identity** (who they are), a **role** (adjuster or supervisor), and **claims assigned to them**. Assignments come from the claims system (CMS). In this pilot that's the synthetic fixtures.

### AWS (Cognito)

1. **Cognito → User pools → `claimsense-users` → Users → Create user.**
   - **Username:** the user ID used in claim assignments, for example `adj-003`.
   - Choose **Don't send an invitation** and **Set a password**.
2. **Groups → `ADJUSTER`** (or `SUPERVISOR`) **→ Add user to group.** A user in neither group is refused with `NO_ROLE_GROUP`.
3. **Make the password permanent** (CloudShell; the password is typed hidden):

```bash
read -s -p "Password: " P; echo
```

```bash
aws cognito-idp admin-set-user-password --user-pool-id <UserPoolId> --username adj-003 --password "$P" --permanent
```

4. **Verify:** sign in (`scripts\aws\get_token.ps1 -User adj-003`) and open a claim assigned to them. A claim assigned to someone else must return **403**.

**To give a new supervisor a team,** add them to `USERS` in `scripts\build_synthetic_data.py` with `"team": [...]`, then rebuild and redeploy (procedure 4, steps 3–6).

### Local

1. Add the user to `USERS` in `scripts\build_synthetic_data.py`. Supervisors also get `"team": ["adj-001", ...]`.
2. Rebuild the fixtures:

```powershell
.\.venv\Scripts\python scripts\build_synthetic_data.py
```

3. Restart the services:

```powershell
docker compose up -d --build
```

4. Issue a token:

```powershell
.\.venv\Scripts\python scripts\dev_token.py adj-003
```

**Removing a user.**
- **AWS:** **Cognito → user → Disable user**, then **Sign out of all sessions**. Existing tokens stop working within 1 hour (token lifetime), and new sign-ins fail at once.
- **Local:** remove them from `USERS` and rebuild.

Every refused request appears in `GET /audit`.

---

## 2. Roll back a deployment

Roll back first and investigate after, whenever an alarm fires within an hour of a deploy, or the smoke check below fails.

### AWS

- **Automatic.** The ECS deployment circuit breaker rolls back a release whose tasks fail their health check. Check **ECS → `claimsense` → service → Deployments**.
- **Manual (CDK).** Redeploy the last good image tag, where every CI build pushes `:<git sha>`:

```powershell
cd infra
```

```powershell
npx -y aws-cdk@2 deploy -c region=us-east-2 -c imageTag=<previous-good-sha>
```

- **Manual (console).** **CloudFormation → `ClaimSense` → Update → Use existing template**, set `ImageTag` to the previous good tag, and **Submit**.
- **Manual (CI).** Re-run the workflow on the last good commit (**Actions → ci → Run workflow**, choosing that commit or branch).

### Local

Redeploy the previous release:

```powershell
docker compose up -d
```

To roll back to a specific commit:

```powershell
git checkout <good-commit>
```

```powershell
docker compose up -d --build
```

### Verify (both)

1. `GET /health` returns 200.
2. As `adj-001`, `POST /decisions` on `CLM-2026-0001` returns 200.
3. As `adj-002`, the same claim returns 403.
4. On the Operations panel, the alarm returns to **OK** within 5 minutes.
5. Write the incident report.

A rehearsed rollback with timings: [`incidents/`](incidents/) (incident drill).

---

## 3. Escalate a flagged claim manually

ClaimSense never finalises anything. A `FLAG` means the adjuster must obtain or resolve something. If, on review, the adjuster decides a specialist must take it (fraud, total loss or injury), they **override** the recommendation with a reason code. The override is recorded and audited.

### In the UI

1. Open the claim's recommendation.
2. Under **Adjuster action**, choose **Override to → ROUTE / SIU** (or `TOTAL_LOSS` or `INJURY`).
3. Enter a **reason code**, e.g. `MANUAL_ESCALATION`, and a comment saying what you saw.
4. Click **Override**. The result shows `OVERRIDDEN by <you>`.
5. Notify the receiving desk (SIU, total loss or injury) through their usual channel, with the claim number and the recommendation ID.

### By API

For scripted or bulk escalation:

```powershell
$t = Get-Content .local\token-adj-001.txt
```

```powershell
Invoke-RestMethod -Method Post "http://localhost:8000/decisions/<recommendation_id>/action" -Headers @{ Authorization = "Bearer $t"; "Idempotency-Key" = [guid]::NewGuid() } -ContentType "application/json" -Body '{"recommendation_id":"<recommendation_id>","action":"OVERRIDE","final_outcome":"ROUTE","final_route_to":"SIU","override_reason_code":"MANUAL_ESCALATION","comment":"why"}'
```

**Rules:**
- A recommendation takes **one** terminal action. A second one returns `409 ALREADY_ACTIONED`.
- Retries with the same `Idempotency-Key` are safe.
- `ROUTE` needs a `final_route_to`; nothing else may carry one.
- The audit row records who, when, the recommended outcome and the final outcome. Supervisors can check it with `GET /audit?resource=recommendation:<id>`.

**If ClaimSense is down,** adjusters decide manually, as before ClaimSense. Record the decision in the claims system and note "ClaimSense unavailable" in the file.

---

## 4. Update the policy corpus

Clause wording drives the Coverage Check agent's decisions, so a corpus change goes through the full eval gate before release.

1. **Edit** `CLAUSES` in `scripts\build_synthetic_data.py`.
   - **Changing a clause's meaning?** Add a **new** clause ID (e.g. `CLS-TL-002`). Never reuse an ID, because old recommendations cite it.
   - **Fixing wording without changing its meaning?** Edit the text and keep the ID.
   - IDs follow `CLS-<2–3 letters>-<3 digits>`.
2. **Update the eval cases** that should cite the new or changed clause (`evals\build_cases.py` or `evals\generated_cases.py`), then rebuild:

```powershell
.\.venv\Scripts\python evals\build_cases.py
```

```powershell
.\.venv\Scripts\python scripts\build_synthetic_data.py
```

The build **fails** if any eval case cites a clause that isn't in the corpus.

3. **Check retrieval finds it.** Add or extend a case in `tests\test_deterministic.py::test_retrieval_finds_the_right_clause`, then:

```powershell
.\.venv\Scripts\python -m pytest -q
```

4. **Run the gate with the model:**

```powershell
.\.venv\Scripts\python evals\run_eval.py
```

5. **Commit and push.** CI runs the tests and the eval gate, and deploys only if the gate passes.
6. **After deploy,** ask for a decision on a claim the change affects, and check `coverage.citations` lists the new clause ID.

The clause index is rebuilt when the door starts, so a redeploy (or `docker compose up -d --build` locally) picks up the new corpus.

---

## Secrets and keys

| Secret | Where | Rotate |
|---|---|---|
| OpenAI API key | Local: `.env` (never committed). AWS: Secrets Manager `claimsense/openai-api-key` | `scripts\aws\set_openai_secret.ps1`, then force a new ECS deployment |
| OBO signing secret | AWS: `claimsense/obo-signing-secret` (generated) | Rotate in Secrets Manager, then redeploy both services together |
| CloudFront origin secret | AWS: `claimsense/cloudfront-origin-secret` | Rotate, then `cdk deploy` or a CloudFormation update, so CloudFront and the ALB rule change together |
| Database credentials | AWS: `claimsense/db` (RDS-managed) | RDS rotation, then redeploy |

## Contacts

- Engagement lead (vendor): `[name, phone]`, available 24×7 during the pilot.
- Client product owner: Director, Auto Claims.
- SIU duty desk: `[channel]`.
