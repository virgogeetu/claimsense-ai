# Deploying ClaimSense AI to AWS without CloudFormation (one EC2 instance)

This runs the same Docker Compose stack as your laptop on one EC2 instance, with an HTTPS proxy (Caddy) that gets a free Let's Encrypt certificate. Nothing here uses CloudFormation or the CDK: you click through the EC2 console and run a few commands on the server.

| | This guide (EC2) | [10](10-aws-onboarding.md) / [11](11-aws-console-deployment.md) (CloudFormation) |
|---|---|---|
| Setup | About 30 minutes, about 10 console steps | One template, 20+ minutes of provisioning |
| Running cost | **About $20/month** (t3.small + 20 GB disk + Elastic IP) | About $90/month |
| Data | SQLite on the instance disk (a Docker volume) | RDS PostgreSQL |
| Scaling and recovery | One server: restart or roll back by hand (runbook) | ECS circuit breaker, multi-AZ network |
| Good for | Capstone demo, deployed frontend URL, evidence screenshots | Production-like operation |

Region: use the one your lab allows (e.g. **us-east-2**) and keep it the same on every page.

## Step 1: launch the instance (EC2 console)

1. Go to **EC2 → Instances → Launch instances**.
2. **Name:** `claimsense`.
3. **AMI:** *Amazon Linux 2023* (64-bit x86).
4. **Instance type:** **t3.small** (2 GB memory). `t3.micro` is too small to build the image.
5. **Key pair:** **Create new key pair**, name `claimsense`, type RSA, format **.pem**. It downloads `claimsense.pem`; keep it safe.
6. **Network settings → Edit → Create security group** `claimsense-sg` with three inbound rules:
   - SSH, port 22, source **My IP**;
   - HTTP, port 80, source **Anywhere (0.0.0.0/0)**, which Let's Encrypt needs to issue the certificate;
   - HTTPS, port 443, source **Anywhere (0.0.0.0/0)**.

   Don't open 8000 or 8001: the app is reachable only through HTTPS.
7. **Storage:** 20 GiB gp3.
8. Click **Launch instance**.

## Step 2: give it a fixed address (Elastic IP)

1. Go to **EC2 → Elastic IPs → Allocate Elastic IP address → Allocate**.
2. Select it, then **Actions → Associate Elastic IP address**, choose the `claimsense` instance, and click **Associate**.
3. Note the IP, e.g. `3.90.12.34`. Your app's hostname is the IP with dashes plus `.sslip.io`, e.g. **`3-90-12-34.sslip.io`**. sslip.io is a free DNS service that resolves that name to the IP. If you have your own domain, point an A record at the IP and use that name instead.

## Step 3: package the code (on your laptop, PowerShell)

```powershell
cd C:\Users\manis\OneDrive\Documents\geetu\claims-copilot-capstone
```

```powershell
git archive --format=zip -o claimsense.zip HEAD
```

This packs the committed code only. Your `.env` and local data stay on the laptop.

Lock down the key file so `ssh` accepts it (Windows), assuming it's in `Downloads`:

```powershell
icacls $env:USERPROFILE\Downloads\claimsense.pem /inheritance:r /grant:r "$($env:USERNAME):R"
```

Copy the package to the server, replacing the IP with yours:

```powershell
scp -i $env:USERPROFILE\Downloads\claimsense.pem claimsense.zip ec2-user@3.90.12.34:~
```

## Step 4: connect and install Docker (on the server)

Connect:

```powershell
ssh -i $env:USERPROFILE\Downloads\claimsense.pem ec2-user@3.90.12.34
```

You can also use **EC2 → Instances → claimsense → Connect → EC2 Instance Connect** in the browser. Then run these one at a time:

```bash
sudo dnf install -y docker unzip && sudo systemctl enable --now docker && sudo usermod -aG docker ec2-user
```

```bash
mkdir -p ~/.docker/cli-plugins && curl -sSL https://github.com/docker/compose/releases/download/v2.29.7/docker-compose-linux-x86_64 -o ~/.docker/cli-plugins/docker-compose && chmod +x ~/.docker/cli-plugins/docker-compose
```

```bash
curl -sSL https://github.com/docker/buildx/releases/download/v0.17.1/buildx-v0.17.1.linux-amd64 -o ~/.docker/cli-plugins/docker-buildx && chmod +x ~/.docker/cli-plugins/docker-buildx
```

Log out (`exit`) and connect again, so your user can run Docker. Then check:

```bash
docker compose version
```

## Step 5: configure (on the server)

```bash
unzip -q claimsense.zip -d claimsense && cd claimsense
```

```bash
cp deploy/ec2/env.example .env && nano .env
```

In `.env`, set:
- `CLAIMSENSE_HOSTNAME` = your `x-x-x-x.sslip.io` name (step 2);
- `OPENAI_API_KEY` = your OpenAI key;
- `CLAIMSENSE_JWT_SECRET` and `CLAIMSENSE_OBO_SECRET` = two **different** values from `openssl rand -hex 32` (run it twice and paste each result). Never keep the dev defaults on a public server.

Save with **Ctrl+O, Enter, Ctrl+X**.

## Step 6: start it

```bash
docker compose -f docker-compose.yml -f deploy/ec2/docker-compose.https.yml up -d --build
```

The first build takes 3–5 minutes. Caddy fetches the HTTPS certificate on the first request. Check:

```bash
docker compose -f docker-compose.yml -f deploy/ec2/docker-compose.https.yml ps
```

```bash
curl -s https://$(grep ^CLAIMSENSE_HOSTNAME .env | cut -d= -f2)/health
```

Open **https://3-90-12-34.sslip.io** (your hostname) in the browser.

**Sign in (dev mode).** Generate a token on the server; it's signed with your server's secret, so laptop tokens won't work:

```bash
docker compose exec api python scripts/dev_token.py adj-001
```

Paste it into the UI and request `CLM-2026-0001`. For the Operations panel, use a `sup-001` token.

## Step 7 (recommended for a public URL): real sign-in with Cognito

Dev tokens are fine for a demo, but anyone holding one can use the app until it expires (8 hours). For real sign-in, all in the console:

1. Go to **Cognito → User pools → Create user pool**. Choose *Traditional web application* or *Single-page application*, sign-in option **Username**, and don't enable self-registration. Name it `claimsense-users`, then **Create**.
2. **App integration → App clients → your client → Edit.** Set authentication flows to **ALLOW_USER_PASSWORD_AUTH** and *Refresh token*. Make sure the client has **no client secret**; if it has one, create a new public client. Note the **Client ID**.
3. Under **Groups**, create **ADJUSTER** and **SUPERVISOR**.
4. Under **Users → Create user**, add `adj-001`, `adj-002` and `sup-001` with passwords, and put each in its group.
5. Make the passwords permanent and get tokens in **CloudShell**, exactly as in [11-aws-console-deployment.md](11-aws-console-deployment.md) steps 5–6.
6. On the server, edit `.env`:
   - `CLAIMSENSE_AUTH_MODE=cognito`
   - `COGNITO_ISSUER=https://cognito-idp.<region>.amazonaws.com/<user pool id>`
   - `COGNITO_CLIENT_ID=<client id>`

   Then restart:

```bash
docker compose -f docker-compose.yml -f deploy/ec2/docker-compose.https.yml up -d
```

From then on, only Cognito access tokens are accepted; dev tokens get a 401.

## Step 8: operate it

| Task | Command (on the server, in `~/claimsense`) |
|---|---|
| Logs | `docker compose logs -f api door` |
| Dashboard and alarms | UI → **Operations** as a supervisor. Alarm changes are also logged as `ALARM ...` in the API log |
| Restart | `docker compose -f docker-compose.yml -f deploy/ec2/docker-compose.https.yml restart` |
| Update to new code | Repeat step 3's `git archive` and `scp`, `unzip -o claimsense.zip -d claimsense`, then step 6's `up -d --build` |
| Roll back | Keep the previous zip: `unzip -o claimsense-previous.zip -d claimsense`, then `up -d --build` (runbook procedure 2) |
| Two-user test against it (from your laptop) | Get tokens on the server for `adj-001`, `adj-002` and `sup-001`, set `CLAIMSENSE_TOKEN_ADJ_001` etc. on the laptop, then `python scripts/two_user_test.py --api https://<hostname> --door none` |
| Back up the audit trail | `docker compose exec api python -c "..."`, or `GET /audit` as a supervisor |
| Stop the app (keeps data) | `docker compose -f docker-compose.yml -f deploy/ec2/docker-compose.https.yml down` |

## Step 9: tear down

1. **EC2 → Instances → claimsense → Instance state → Terminate.** This deletes the disk and its data.
2. **EC2 → Elastic IPs → Release** the address. An unattached Elastic IP is still billed.
3. Delete the security group `claimsense-sg` and the key pair if you no longer need them.
4. Delete the Cognito user pool if you created one.

## Troubleshooting

| Symptom | Fix |
|---|---|
| Browser shows a certificate error or Caddy logs `challenge failed` | Port 80 must be open to Anywhere, and `CLAIMSENSE_HOSTNAME` must match your Elastic IP. Check `docker compose logs https` |
| `docker: permission denied` | Log out and back in after step 4's `usermod` |
| Build stops with `Killed` | Out of memory: use **t3.small** or larger |
| `502` from Caddy | The API isn't up yet: `docker compose ps`, then `docker compose logs api` |
| Every decision `FLAG` with origin `fallback` | `OPENAI_API_KEY` is invalid or out of credit; fix `.env`, then `up -d` |
| 401 with `TOKEN_BAD_SIGNATURE_OR_CLAIMS` | The token was made on your laptop: generate it on the server (step 6) |
