# Deploying ClaimSense AI from the AWS console (no access keys on your laptop)

This is the same stack as [10-aws-onboarding.md](10-aws-onboarding.md), deployed by clicking through the AWS console. The one part that needs commands, building and pushing the container image, runs in **AWS CloudShell**: a terminal inside the console that is already signed in as you. Nothing here needs `aws configure`, access keys or the CDK.

You need:
- the template [`deploy/claimsense-console.template.json`](../deploy/claimsense-console.template.json) from this repo;
- the repo as a ZIP: GitHub → `virgogeetu/claimsense-ai` → **Code → Download ZIP**;
- your OpenAI key.

**Region.** Pick the lab's region in the console's top-right region menu, e.g. **US East (Ohio) us-east-2**, and keep it the same on every page below.

## Step 1: create the stack (CloudFormation, about 20 minutes)

1. Open **CloudFormation → Stacks → Create stack → With new resources (standard)**.
2. Choose **Choose an existing template → Upload a template file**, pick `deploy/claimsense-console.template.json`, then click **Next**.
3. Enter **Stack name** `ClaimSense` and these parameters, then click **Next**:

| Parameter | Value |
|---|---|
| `DesiredCount` | **0**, because the image isn't in ECR yet |
| `ImageTag` | `latest` |
| `Model` | `gpt-5` |
| `GitHubRepo` | `virgogeetu/claimsense-ai` |
| `CreateGitHubOidcProvider` | `yes`. Choose `no` if **IAM → Identity providers** already lists `token.actions.githubusercontent.com` |
| `AlarmEmail` | optional, your email for alarms |

4. On **Configure stack options**, leave the defaults and click **Next**.
5. On **Review**, tick **"I acknowledge that AWS CloudFormation might create IAM resources with custom names"**, then click **Submit**.
6. Wait for **CREATE_COMPLETE** (refresh the Events tab). Open the **Outputs** tab and keep it open: you need `AppUrl`, `UserPoolId`, `UserPoolClientId`, `EcrRepositoryUri` and `CiRoleArn`.

If it fails, the **Events** tab shows the first red `CREATE_FAILED` row with the reason. Lab accounts often block a service or IAM. Note the reason, delete the stack, fix it, and retry.

## Step 2: store the OpenAI key (Secrets Manager)

1. Open **Secrets Manager → Secrets → `claimsense/openai-api-key`**.
2. Click **Retrieve secret value**, then **Edit**.
3. On the **Plaintext** tab, replace `REPLACE_ME` with your OpenAI key (nothing else: no quotes, no spaces), then click **Save**.

## Step 3: build and push the image (CloudShell)

1. Click the **CloudShell** icon (`>_`) in the console's top bar and wait for the prompt.
2. Choose **Actions → Upload file** and upload the repo ZIP.
3. Run these, one at a time. Replace `us-east-2` if your region is different:

```bash
unzip -q claimsense-ai-main.zip && cd claimsense-ai-main
```

```bash
REGION=us-east-2; REG=$(aws sts get-caller-identity --query Account --output text).dkr.ecr.$REGION.amazonaws.com
```

```bash
aws ecr get-login-password --region $REGION | docker login --username AWS --password-stdin $REG
```

```bash
docker build -t $REG/claimsense:latest .
```

```bash
docker push $REG/claimsense:latest
```

4. Check **ECR → Repositories → `claimsense`**. It should list the tag `latest`.

If CloudShell runs out of space, run `docker system prune -af`, then repeat the build and push. If the ZIP folder has a different name, `ls` shows it.

## Step 4: start the services (CloudFormation update)

1. Open **CloudFormation → `ClaimSense` → Update → Use existing template → Next**.
2. Change **`DesiredCount`** to **1**, click **Next → Next**, tick the IAM acknowledgement, and **Submit**.
3. Wait for **UPDATE_COMPLETE**. In **ECS → Clusters → `claimsense`**, both services should show **1/1 Running**.
4. Open the **`AppUrl`** output with `/health` on the end. You should see `{"status":"ok", ...}`.

## Step 5: create the users (Cognito, then CloudShell for the password)

1. Open **Cognito → User pools → `claimsense-users` → Users → Create user**.
2. Fill it in:
   - **Username:** `adj-001`;
   - **Invitation message:** *Don't send an invitation*;
   - **Temporary password:** *Set a password*, and type one with 12+ characters including a symbol;
   - then click **Create user**.
3. Repeat for `adj-002` and `sup-001`.
4. Open **Groups**:
   - `ADJUSTER` → **Add user to group** → `adj-001` and `adj-002`;
   - `SUPERVISOR` → **Add user to group** → `sup-001`.
5. Console-created passwords are temporary. Make each one permanent in CloudShell. `read -s` hides what you type, and nothing lands in the command history. Replace `USER_POOL_ID` with the output value, and run the pair once per user:

```bash
read -s -p "Password for adj-001: " P; echo
```

```bash
aws cognito-idp admin-set-user-password --user-pool-id USER_POOL_ID --username adj-001 --password "$P" --permanent
```

## Step 6: sign in and use it

1. In CloudShell, get an access token (valid for 1 hour). Replace `CLIENT_ID` with `UserPoolClientId`:

```bash
read -s -p "Password for adj-001: " P; echo
```

```bash
aws cognito-idp initiate-auth --auth-flow USER_PASSWORD_AUTH --client-id CLIENT_ID --auth-parameters "USERNAME=adj-001,PASSWORD=$P" --query AuthenticationResult.AccessToken --output text
```

2. Select and copy the long token it prints.
3. Open **`AppUrl`**, paste the token into **Bearer token**, enter `CLM-2026-0001`, and click **Get first decision**.
4. **Two-user check:** get a token for `adj-002` the same way and try the same claim. It should be refused: *NOT_ENTITLED*, with no claim data.

## Step 7: check monitoring

- **CloudWatch → Dashboards → `ClaimSense`**: call volume, 5xx error rate, p95 latency.
- **CloudWatch → Alarms**: `claimsense-p95-latency-over-120s` and `claimsense-5xx-error-rate-over-2pct`.
- **CloudWatch → Log groups**: `/claimsense/api` and `/claimsense/door`.
- **Audit export:** with a `sup-001` token, `GET <AppUrl>/audit` returns the audit rows.

## Step 8 (optional): automatic deploys from GitHub

In GitHub, open **Settings → Secrets and variables → Actions** and add:
- secret `OPENAI_API_KEY`;
- variable `AWS_ROLE_ARN` = the `CiRoleArn` output;
- variable `AWS_REGION` = your region;
- variable `ECS_CLUSTER` = `claimsense`.

From then on, every push to `main` that passes the eval gate is pushed to ECR and rolled out.

## Tear down (about $90/month while running)

1. **ECR → `claimsense`** → select all images → **Delete**. In console mode the stack can't delete a repository that still holds images.
2. **CloudFormation → `ClaimSense` → Delete**.
3. Later, **RDS → Snapshots** → delete the final snapshot once you no longer need the audit data.

## Regenerating the template (only if `infra/` changes)

```powershell
cd infra
```

```powershell
npx -y aws-cdk@2 synth -c consoleTemplate=true --quiet
```

Then copy `infra/cdk.out/ClaimSense.template.json` to `deploy/claimsense-console.template.json`, removing its `Rules` block if one is present.
