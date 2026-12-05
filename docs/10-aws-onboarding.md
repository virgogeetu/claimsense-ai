# Onboarding ClaimSense AI to AWS

This guide takes the stack from your laptop to AWS with the CDK app in [`infra/`](../infra/). Budget about 45 minutes the first time; most of it is waiting for RDS and CloudFront. Design decisions: ADR-008 and ADR-015 in [DECISIONS.md](../DECISIONS.md).

## 1. What gets created

```mermaid
flowchart LR
  U["Adjuster browser"] -- "HTTPS + Cognito access token" --> CF["CloudFront<br/>(HTTPS, no caching)"]
  CF -- "HTTP + secret X-Origin-Verify header" --> ALB["Application Load Balancer<br/>(403 without the header)"]
  ALB --> API["API service<br/>ECS Fargate"]
  API -- "OBO token, door.claimsense.local:8001" --> DOOR["Door service<br/>ECS Fargate, no public route"]
  API & DOOR --> RDS[("RDS PostgreSQL 16<br/>isolated subnets, encrypted")]
  API -- "JWKS" --> COG["Cognito user pool<br/>groups = roles"]
  API --> OAI["OpenAI API"]
  SM["Secrets Manager<br/>OpenAI key, OBO secret,<br/>origin secret, DB creds"] -.-> API & DOOR
  API & DOOR -.-> CW["CloudWatch<br/>logs, dashboard, alarms -> SNS"]
  GH["GitHub Actions<br/>(OIDC role)"] -- "push image, roll services" --> ECR["ECR"] & API & DOOR
```

| Piece | AWS service | Notes |
|---|---|---|
| Network | VPC, 2 AZs, public + isolated subnets, **no NAT gateway** | Tasks get public IPs to reach ECR and OpenAI. Security groups admit only ALB → API → door, and app → database |
| HTTPS for users | CloudFront (default `*.cloudfront.net` certificate) | Forwards `Authorization`, caches nothing. The read timeout is 180 s because agents take ~1 min |
| Load balancer | ALB, port 80 | Answers 403 unless the request carries CloudFront's secret origin header, so nobody can bypass HTTPS |
| API, door | ECS Fargate, 0.5 vCPU / 1 GB each | Same image as local. The door is reachable only from the API, through Cloud Map (`door.claimsense.local`). The deployment circuit breaker rolls back failed deploys |
| Data | RDS PostgreSQL 16, `db.t4g.micro` | Same tables as local SQLite. Audit is append-only by trigger and hash-chained. A final snapshot is kept on delete |
| Users | Cognito user pool, groups `ADJUSTER` and `SUPERVISOR` | The API checks Cognito access tokens (RS256 against the pool's keys, issuer, client, `token_use`) and maps group → role |
| Secrets | Secrets Manager | OpenAI key (you set it), OBO signing secret, origin secret and DB credentials are generated |
| Ops | CloudWatch | Log groups `/claimsense/api` and `/claimsense/door`; dashboard **ClaimSense** (calls, 5xx %, p95); alarms at p95 > 120 s and 5xx > 2%, to SNS |
| CI | IAM role `claimsense-github-ci` trusted through GitHub OIDC | Only `main` of `virgogeetu/claimsense-ai`. Can push to ECR and roll the two services, nothing else |

**Cost while running:** about **$90/month**. That's roughly Fargate ×2 $36, ALB $18, RDS $13, public IPv4 addresses $14, plus CloudWatch, Secrets Manager and CloudFront. OpenAI usage is extra. Tear it down when you aren't demoing (§8).

## 2. Before you start

1. **Sign in to the lab portal yourself** and open the AWS console it gives you. Note the **region** the lab allows (examples below use `eu-west-2`; replace it everywhere).
2. **Get CLI credentials** from the lab: an access key, or the "AWS CLI credentials" block many labs show. You'll type them in step 3.1; never paste them into chat or a file in the repo.
3. **Install the tools** (Node 24 and Docker are already on this machine):

```powershell
winget install -e --id Amazon.AWSCLI
```

Close and reopen the terminal, then check:

```powershell
aws --version
```

> **Lab accounts are often restricted.** CDK bootstrap must be able to create IAM roles, and the stack uses CloudFront, Cognito, RDS and ECS. If any step fails with `AccessDenied` or an SCP message, note the service and ask the lab admin. The common workaround for IAM limits is `-c createGithubOidc=false` (if the account already has the GitHub OIDC provider).

## 3. First deployment

Run everything from the repo root in PowerShell.

**3.1 Configure the CLI with the lab credentials.** You type them at the prompts:

```powershell
aws configure
```

```powershell
aws sts get-caller-identity
```

If the lab gave you a session token as well, also run `aws configure set aws_session_token <token>`. Again, type it yourself.

**3.2 Install the CDK app's dependencies and bootstrap the account (once per account and region):**

```powershell
.\.venv\Scripts\python -m pip install -r infra\requirements.txt
```

```powershell
cd infra
```

```powershell
npx -y aws-cdk@2 bootstrap -c region=eu-west-2
```

**3.3 Deploy the infrastructure with no tasks running yet** (the image isn't in ECR yet). This takes 15–25 minutes:

```powershell
npx -y aws-cdk@2 deploy -c region=eu-west-2 -c desiredCount=0 --outputs-file ..\.local\aws-outputs.json
```

```powershell
cd ..
```

The outputs (`AppUrl`, `UserPoolId`, `UserPoolClientId`, `EcrRepositoryUri`, `CiRoleArn`, …) are saved in `.local\aws-outputs.json`.

**3.4 Store the OpenAI key** (read from your `.env`, never printed):

```powershell
powershell -ExecutionPolicy Bypass -File scripts\aws\set_openai_secret.ps1 -Region eu-west-2
```

**3.5 Build and push the image** (Docker Desktop must be running):

```powershell
powershell -ExecutionPolicy Bypass -File scripts\aws\push_image.ps1 -Region eu-west-2
```

**3.6 Start the services:**

```powershell
cd infra
```

```powershell
npx -y aws-cdk@2 deploy -c region=eu-west-2 -c desiredCount=1 --outputs-file ..\.local\aws-outputs.json
```

```powershell
cd ..
```

Add `-c alarmEmail=you@example.com` if you want alarm emails; SNS sends a confirmation link first.

## 4. Users and sign-in

**4.1 Create `adj-001`, `adj-002` and `sup-001`.** Use the `UserPoolId` from the outputs; you choose each password at a hidden prompt:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\aws\create_users.ps1 -Region eu-west-2 -UserPoolId <UserPoolId>
```

**4.2 Get a token** (`UserPoolClientId` from the outputs). It's saved to `.local\token-adj-001.txt` and copied to the clipboard:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\aws\get_token.ps1 -Region eu-west-2 -ClientId <UserPoolClientId> -User adj-001
```

**4.3 Use it:** open the **`AppUrl`** (`https://xxxx.cloudfront.net`), paste the token, enter `CLM-2026-0001`, and click **Get first decision**. Local dev tokens are refused in AWS: only Cognito tokens are accepted.

## 5. Check it works

| Check | How | Expected |
|---|---|---|
| Health | `https://<AppUrl>/health` | `{"status":"ok", ...}` |
| No token | `POST /decisions` with no header | 401, audited |
| ALB bypass | `http://<ALB DNS>/health` (EC2 console → Load Balancers) | 403 "Use the CloudFront URL" |
| Door not public | No load balancer or public route exists for the door | — |
| Two-user test | Get tokens for `adj-001`, `adj-002` and `sup-001` (step 4.2), then run the script below | PASS: 200 / 403 / 401 with audit rows |

Load the three tokens and run the two-user test (MCP is skipped because the door has no public route in AWS):

```powershell
foreach ($u in "adj-001","adj-002","sup-001") { Set-Item "env:CLAIMSENSE_TOKEN_$($u.ToUpper().Replace('-','_'))" (Get-Content ".local\token-$u.txt") }
```

```powershell
.\.venv\Scripts\python scripts\two_user_test.py --api https://<AppUrl-host> --door none
```

## 6. Hook up CI/CD

In GitHub → **virgogeetu/claimsense-ai** → Settings → Secrets and variables → Actions:

| Kind | Name | Value |
|---|---|---|
| Secret | `OPENAI_API_KEY` | your key (needed for the eval gate) |
| Variable | `AWS_ROLE_ARN` | `CiRoleArn` output |
| Variable | `AWS_REGION` | e.g. `eu-west-2` |
| Variable | `ECS_CLUSTER` | `claimsense` |

From then on, every push to `main` runs tests, then the eval gate, then pushes the image to ECR (`:<sha>` and `:latest`), then rolls both ECS services and waits until they're stable. A red gate stops everything before the push. **Rollback:** re-tag a previous `:<sha>` image as `:latest` in ECR and re-run the deploy step, or run the workflow on an earlier commit.

## 7. Evidence for the final submission

Take annotated screenshots of each of these:
- the ECS cluster with both services running;
- CloudWatch dashboard **ClaimSense** and the two alarms;
- the ECR repository with image tags;
- a log line from `/claimsense/api` and audit rows via `GET /audit` as `sup-001`;
- the Cognito pool's groups;
- the green CI run that deployed;
- the two-user test report from §5.

## 8. Tear down

```powershell
cd infra
```

```powershell
npx -y aws-cdk@2 destroy -c region=eu-west-2
```

This removes everything except the RDS final snapshot. Delete that in RDS → Snapshots once you're sure you don't need the audit data. The ECR repository is emptied and deleted with the stack.

## 9. Troubleshooting

| Symptom | Likely cause | Fix |
|---|---|---|
| `cdk bootstrap` AccessDenied | Lab blocks IAM role creation | Ask the lab admin; use a lab account with bootstrap rights |
| Stack stuck on ECS service | Deployed with `desiredCount=1` before an image existed | Run 3.3 with `desiredCount=0`, push (3.5), then 3.6 |
| 401 `TOKEN_WRONG_CLIENT_OR_USE` | Pasted the ID token | Use `get_token.ps1`, which returns the **access** token |
| 401 `NO_ROLE_GROUP` | User not in `ADJUSTER` or `SUPERVISOR` | Re-run `create_users.ps1` |
| 504 from CloudFront | Agents took over 180 s | Check the p95 widget; lower reasoning effort (`CLAIMSENSE_REASONING_EFFORT`) |
| Every outcome `FLAG` with origin `fallback` | OpenAI key not set, or spend limit hit | Re-run 3.4; check the OpenAI project's limits; read `/claimsense/api` logs |
