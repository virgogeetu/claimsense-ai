"""CDK entry point. See docs/10-aws-onboarding.md.

Context (pass with -c key=value):
  region            AWS region (default eu-west-2, or CDK_DEFAULT_REGION)
  imageTag          image tag in the ECR repo the services run (default latest)
  desiredCount      tasks per service; use 0 for the very first deploy, before an image exists (default 1)
  model             OpenAI model for the agents (default gpt-5)
  githubRepo        owner/name allowed to deploy through the CI role (default virgogeetu/claimsense-ai)
  createGithubOidc  false if the account already has the GitHub OIDC provider (default true)
  alarmEmail        email subscribed to the alarm topic (optional)
"""
import os

import aws_cdk as cdk

from claimsense_stack import ClaimSenseStack

app = cdk.App()
ctx = app.node.try_get_context
# consoleTemplate=true: a region- and account-agnostic template for the CloudFormation console, without the
# bootstrap-version check (see deploy/claimsense-console.template.json and docs/11-aws-console-deployment.md).
console = str(ctx("consoleTemplate") or "false").lower() == "true"
ClaimSenseStack(
    app, "ClaimSense",
    env=None if console else cdk.Environment(account=os.getenv("CDK_DEFAULT_ACCOUNT"),
                                             region=ctx("region") or os.getenv("CDK_DEFAULT_REGION") or "eu-west-2"),
    synthesizer=cdk.DefaultStackSynthesizer(generate_bootstrap_version_rule=False) if console else None,
    console_mode=console,
    image_tag=ctx("imageTag") or "latest",
    desired_count=int(ctx("desiredCount") if ctx("desiredCount") is not None else 1),
    model=ctx("model") or "gpt-5",
    github_repo=ctx("githubRepo") or "virgogeetu/claimsense-ai",
    create_github_oidc=str(ctx("createGithubOidc") or "true").lower() == "true",
    alarm_email=ctx("alarmEmail"),
    description="ClaimSense AI: claims adjudication co-pilot (synthetic data only)",
)
cdk.Tags.of(app).add("project", "claimsense")
cdk.Tags.of(app).add("data", "synthetic-only")
app.synth()
