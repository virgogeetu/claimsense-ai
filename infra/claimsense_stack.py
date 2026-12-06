"""ClaimSense AI on AWS (ADR-008, ADR-015). One stack, one region.

    Internet ──HTTPS──▶ CloudFront ──HTTP + X-Origin-Verify──▶ ALB ──▶ API (ECS Fargate)
                                                                      │  OBO token, Cloud Map
                                                                      ▼
                                                                    Door (ECS Fargate, no public route)
    API + door ──▶ RDS PostgreSQL (isolated subnets)          Users ──▶ Cognito user pool (groups = roles)
    Secrets Manager: OpenAI key, OBO signing secret, origin secret, DB credentials
    CloudWatch: logs, dashboard (calls, errors, p95 latency), alarms -> SNS
    GitHub Actions (OIDC role): push image to ECR, roll the ECS services

No NAT gateway: tasks run in public subnets with public IPs (to reach ECR and the OpenAI API), but their security
groups accept traffic only from the ALB (API) or the API (door). The database has no route to the internet.
"""
from __future__ import annotations

from aws_cdk import (CfnCondition, CfnOutput, CfnParameter, Duration, Fn, RemovalPolicy, SecretValue, Stack,
                     aws_certificatemanager as acm,
                     aws_cloudfront as cf, aws_cloudfront_origins as origins, aws_cloudwatch as cw,
                     aws_cloudwatch_actions as cw_actions, aws_cognito as cognito, aws_ec2 as ec2, aws_ecr as ecr,
                     aws_ecs as ecs, aws_elasticloadbalancingv2 as elbv2, aws_iam as iam, aws_logs as logs,
                     aws_rds as rds, aws_secretsmanager as sm, aws_servicediscovery as sd, aws_sns as sns,
                     aws_sns_subscriptions as subs)
from constructs import Construct

ORIGIN_HEADER = "X-Origin-Verify"


class ClaimSenseStack(Stack):
    def __init__(self, scope: Construct, cid: str, *, image_tag: str, desired_count: int, model: str,
                 github_repo: str, create_github_oidc: bool, alarm_email: str | None, console_mode: bool = False,
                 **kw) -> None:
        super().__init__(scope, cid, **kw)
        # Console mode: a self-contained template for the CloudFormation console (no CDK, no bootstrap, no asset
        # Lambdas). The deploy-time choices become stack parameters on the console form.
        if console_mode:
            p_count = CfnParameter(self, "DesiredCount", type="Number", default=0, allowed_values=["0", "1", "2"],
                                   description="Tasks per service. 0 until the image is in ECR, then 1.")
            p_tag = CfnParameter(self, "ImageTag", default="latest", description="Image tag in the claimsense ECR repo")
            p_model = CfnParameter(self, "Model", default=model, description="OpenAI model for the agents")
            p_repo = CfnParameter(self, "GitHubRepo", default=github_repo, description="owner/name allowed to deploy via CI")
            p_oidc = CfnParameter(self, "CreateGitHubOidcProvider", default="yes", allowed_values=["yes", "no"],
                                  description="no if the account already has token.actions.githubusercontent.com")
            p_email = CfnParameter(self, "AlarmEmail", default="", description="Email for alarm notifications (optional)")
            desired_count, image_tag, model, github_repo = (p_count.value_as_number, p_tag.value_as_string,
                                                            p_model.value_as_string, p_repo.value_as_string)

        # ---- network ----------------------------------------------------------------------------------------
        vpc = ec2.Vpc(self, "Vpc", max_azs=2, nat_gateways=0, subnet_configuration=[
            ec2.SubnetConfiguration(name="public", subnet_type=ec2.SubnetType.PUBLIC, cidr_mask=24),
            ec2.SubnetConfiguration(name="data", subnet_type=ec2.SubnetType.PRIVATE_ISOLATED, cidr_mask=24)])
        alb_sg = ec2.SecurityGroup(self, "AlbSg", vpc=vpc, description="ALB: HTTP from CloudFront (header-checked)")
        api_sg = ec2.SecurityGroup(self, "ApiSg", vpc=vpc, description="API tasks: only from the ALB")
        door_sg = ec2.SecurityGroup(self, "DoorSg", vpc=vpc, description="Door tasks: only from the API")
        db_sg = ec2.SecurityGroup(self, "DbSg", vpc=vpc, description="PostgreSQL: only from API and door",
                                  allow_all_outbound=False)
        alb_sg.add_ingress_rule(ec2.Peer.any_ipv4(), ec2.Port.tcp(80), "CloudFront origin fetches")
        api_sg.add_ingress_rule(alb_sg, ec2.Port.tcp(8000), "ALB to API")
        door_sg.add_ingress_rule(api_sg, ec2.Port.tcp(8001), "API to door (OBO token required)")
        for sg in (api_sg, door_sg):
            db_sg.add_ingress_rule(sg, ec2.Port.tcp(5432), "app to PostgreSQL")

        # ---- secrets ----------------------------------------------------------------------------------------
        openai_secret = sm.Secret(self, "OpenAiKey", secret_name="claimsense/openai-api-key",
                                  description="OpenAI API key. Set the value after deploy (see docs/10-aws-onboarding.md).",
                                  secret_string_value=SecretValue.unsafe_plain_text("REPLACE_ME"))
        obo_secret = sm.Secret(self, "OboSecret", secret_name="claimsense/obo-signing-secret",
                               generate_secret_string=sm.SecretStringGenerator(password_length=64, exclude_punctuation=True))
        origin_secret = sm.Secret(self, "OriginSecret", secret_name="claimsense/cloudfront-origin-secret",
                                  generate_secret_string=sm.SecretStringGenerator(password_length=48, exclude_punctuation=True))

        # ---- database ---------------------------------------------------------------------------------------
        db = rds.DatabaseInstance(
            self, "Db", engine=rds.DatabaseInstanceEngine.postgres(version=rds.PostgresEngineVersion.VER_16),
            instance_type=ec2.InstanceType.of(ec2.InstanceClass.BURSTABLE4_GRAVITON, ec2.InstanceSize.MICRO),
            vpc=vpc, vpc_subnets=ec2.SubnetSelection(subnet_type=ec2.SubnetType.PRIVATE_ISOLATED),
            security_groups=[db_sg], credentials=rds.Credentials.from_generated_secret("claimsense",
                                                                                     secret_name="claimsense/db"),
            database_name="claimsense", allocated_storage=20, storage_encrypted=True, multi_az=False,
            backup_retention=Duration.days(1), deletion_protection=False,
            removal_policy=RemovalPolicy.SNAPSHOT, publicly_accessible=False)

        # ---- identity: Cognito user pool, groups are roles --------------------------------------------------
        pool = cognito.UserPool(self, "Users", user_pool_name="claimsense-users", self_sign_up_enabled=False,
                                sign_in_aliases=cognito.SignInAliases(username=True),
                                mfa=cognito.Mfa.OPTIONAL, mfa_second_factor=cognito.MfaSecondFactor(sms=False, otp=True),
                                password_policy=cognito.PasswordPolicy(min_length=12, require_symbols=True),
                                account_recovery=cognito.AccountRecovery.NONE,
                                removal_policy=RemovalPolicy.DESTROY)
        client = pool.add_client("ApiClient", user_pool_client_name="claimsense-api", generate_secret=False,
                                 auth_flows=cognito.AuthFlow(user_password=True, user_srp=True),
                                 access_token_validity=Duration.hours(1), id_token_validity=Duration.hours(1),
                                 prevent_user_existence_errors=True)
        for group in ("ADJUSTER", "SUPERVISOR"):
            cognito.CfnUserPoolGroup(self, f"Group{group}", user_pool_id=pool.user_pool_id, group_name=group)
        issuer = f"https://cognito-idp.{self.region}.amazonaws.com/{pool.user_pool_id}"

        # ---- images, cluster, logs -------------------------------------------------------------------------
        repo = ecr.Repository(self, "Repo", repository_name="claimsense", image_scan_on_push=True,
                              # empty_on_delete needs a CDK asset Lambda; in console mode delete images by hand
                              removal_policy=RemovalPolicy.DESTROY, empty_on_delete=not console_mode,
                              lifecycle_rules=[ecr.LifecycleRule(max_image_count=30)])
        image = ecs.ContainerImage.from_ecr_repository(repo, image_tag)
        cluster = ecs.Cluster(self, "Cluster", cluster_name="claimsense", vpc=vpc,
                              container_insights_v2=ecs.ContainerInsights.ENABLED)
        namespace = sd.PrivateDnsNamespace(self, "Ns", name="claimsense.local", vpc=vpc)

        db_secrets = {k: ecs.Secret.from_secrets_manager(db.secret, field) for k, field in
                      {"DB_HOST": "host", "DB_PORT": "port", "DB_USERNAME": "username", "DB_PASSWORD": "password",
                       "DB_NAME": "dbname"}.items()}
        common_secrets = {**db_secrets, "CLAIMSENSE_OBO_SECRET": ecs.Secret.from_secrets_manager(obo_secret)}

        def task(name: str, port: int, command: list[str], env: dict, secrets: dict) -> ecs.FargateTaskDefinition:
            td = ecs.FargateTaskDefinition(self, f"{name}Task", cpu=512, memory_limit_mib=1024,
                                           runtime_platform=ecs.RuntimePlatform(
                                               cpu_architecture=ecs.CpuArchitecture.X86_64,
                                               operating_system_family=ecs.OperatingSystemFamily.LINUX))
            td.add_container(name, image=image, command=command, environment=env, secrets=secrets,
                             port_mappings=[ecs.PortMapping(container_port=port, name=name.lower())],
                             logging=ecs.LogDrivers.aws_logs(stream_prefix=name.lower(), log_group=logs.LogGroup(
                                 self, f"{name}Logs", log_group_name=f"/claimsense/{name.lower()}",
                                 retention=logs.RetentionDays.ONE_MONTH, removal_policy=RemovalPolicy.DESTROY)),
                             health_check=ecs.HealthCheck(command=["CMD", "python", "-c",
                                 f"import urllib.request; urllib.request.urlopen('http://localhost:{port}/health')"],
                                 interval=Duration.seconds(15), retries=3, start_period=Duration.seconds(30)))
            return td

        # ---- door: no load balancer, reachable only from the API over Cloud Map ---------------------------
        door_td = task("Door", 8001, ["uvicorn", "claimsense.door.app:app", "--factory", "--host", "0.0.0.0",
                                      "--port", "8001"], {"CLAIMSENSE_AUTH_MODE": "cognito"}, common_secrets)
        door = ecs.FargateService(self, "DoorService", service_name="claimsense-door", cluster=cluster,
                                  task_definition=door_td, desired_count=desired_count, assign_public_ip=True,
                                  security_groups=[door_sg], vpc_subnets=ec2.SubnetSelection(subnet_type=ec2.SubnetType.PUBLIC),
                                  circuit_breaker=ecs.DeploymentCircuitBreaker(rollback=True),
                                  min_healthy_percent=100, max_healthy_percent=200,  # start new task before stopping old
                                  cloud_map_options=ecs.CloudMapOptions(name="door", cloud_map_namespace=namespace))

        # ---- API: behind the ALB, which only forwards requests carrying CloudFront's origin header ----------
        api_td = task("Api", 8000, ["uvicorn", "claimsense.api.app:app", "--factory", "--host", "0.0.0.0",
                                    "--port", "8000"],
                      {"CLAIMSENSE_AUTH_MODE": "cognito", "COGNITO_ISSUER": issuer,
                       "COGNITO_CLIENT_ID": client.user_pool_client_id, "CLAIMSENSE_MODEL": model,
                       "CLAIMSENSE_DOOR_URL": "http://door.claimsense.local:8001"},
                      {**common_secrets, "OPENAI_API_KEY": ecs.Secret.from_secrets_manager(openai_secret)})
        api = ecs.FargateService(self, "ApiService", service_name="claimsense-api", cluster=cluster,
                                 task_definition=api_td, desired_count=desired_count, assign_public_ip=True,
                                 security_groups=[api_sg], vpc_subnets=ec2.SubnetSelection(subnet_type=ec2.SubnetType.PUBLIC),
                                 circuit_breaker=ecs.DeploymentCircuitBreaker(rollback=True),
                                  min_healthy_percent=100, max_healthy_percent=200,  # start new task before stopping old
                                 health_check_grace_period=Duration.seconds(60))
        api.node.add_dependency(door)

        alb = elbv2.ApplicationLoadBalancer(self, "Alb", vpc=vpc, internet_facing=True, security_group=alb_sg,
                                            idle_timeout=Duration.seconds(300))  # agents can take ~1-2 min
        listener = alb.add_listener("Http", port=80, open=False, default_action=elbv2.ListenerAction.fixed_response(
            403, content_type="application/json", message_body='{"error_code":"FORBIDDEN","message":"Use the CloudFront URL"}'))
        target = elbv2.ApplicationTargetGroup(self, "ApiTargets", vpc=vpc, port=8000,
                                              protocol=elbv2.ApplicationProtocol.HTTP, targets=[api],
                                              health_check=elbv2.HealthCheck(path="/health", healthy_http_codes="200"),
                                              deregistration_delay=Duration.seconds(30))
        listener.add_action("FromCloudFront", priority=10, action=elbv2.ListenerAction.forward([target]),
                            conditions=[elbv2.ListenerCondition.http_header(
                                ORIGIN_HEADER, [origin_secret.secret_value.unsafe_unwrap()])])

        # ---- HTTPS for users: CloudFront in front of the ALB, no caching, Authorization forwarded ----------
        dist = cf.Distribution(self, "Cdn", comment="ClaimSense AI", default_behavior=cf.BehaviorOptions(
            origin=origins.LoadBalancerV2Origin(alb, protocol_policy=cf.OriginProtocolPolicy.HTTP_ONLY,
                                                read_timeout=Duration.seconds(180), keepalive_timeout=Duration.seconds(60),
                                                custom_headers={ORIGIN_HEADER: origin_secret.secret_value.unsafe_unwrap()}),
            viewer_protocol_policy=cf.ViewerProtocolPolicy.REDIRECT_TO_HTTPS,
            allowed_methods=cf.AllowedMethods.ALLOW_ALL, cache_policy=cf.CachePolicy.CACHING_DISABLED,
            origin_request_policy=cf.OriginRequestPolicy.ALL_VIEWER_EXCEPT_HOST_HEADER))

        # ---- access for tasks ------------------------------------------------------------------------------
        for td in (door_td, api_td):
            repo.grant_pull(td.obtain_execution_role())

        # ---- observability: dashboard + alarms (calls, error rate, p95 latency) -----------------------------
        lb = alb.metrics
        calls = lb.request_count(period=Duration.minutes(5), statistic="Sum")
        errors5xx = alb.metrics.http_code_target(elbv2.HttpCodeTarget.TARGET_5XX_COUNT, period=Duration.minutes(5),
                                                 statistic="Sum")
        error_rate = cw.MathExpression(expression="100 * IF(calls > 0, err / calls, 0)", label="5xx error rate (%)",
                                       using_metrics={"calls": calls, "err": errors5xx}, period=Duration.minutes(5))
        p95 = lb.target_response_time(period=Duration.minutes(5), statistic="p95")
        topic = sns.Topic(self, "Alarms", topic_name="claimsense-alarms")
        if console_mode:
            has_email = CfnCondition(self, "HasAlarmEmail", expression=Fn.condition_not(Fn.condition_equals(p_email, "")))
            sns.CfnSubscription(self, "AlarmEmailSub", topic_arn=topic.topic_arn, protocol="email",
                                endpoint=p_email.value_as_string).cfn_options.condition = has_email
        elif alarm_email:
            topic.add_subscription(subs.EmailSubscription(alarm_email))
        alarms = [
            cw.Alarm(self, "P95Latency", alarm_name="claimsense-p95-latency-over-120s", metric=p95, threshold=120,
                     evaluation_periods=1, comparison_operator=cw.ComparisonOperator.GREATER_THAN_THRESHOLD,
                     treat_missing_data=cw.TreatMissingData.NOT_BREACHING,
                     alarm_description="p95 end-to-end latency above the 120 s success criterion"),
            cw.Alarm(self, "ErrorRate", alarm_name="claimsense-5xx-error-rate-over-2pct", metric=error_rate, threshold=2,
                     evaluation_periods=1, comparison_operator=cw.ComparisonOperator.GREATER_THAN_THRESHOLD,
                     treat_missing_data=cw.TreatMissingData.NOT_BREACHING,
                     alarm_description="More than 2% of API responses are 5xx"),
        ]
        for a in alarms:
            a.add_alarm_action(cw_actions.SnsAction(topic))
        dash = cw.Dashboard(self, "Dashboard", dashboard_name="ClaimSense")
        dash.add_widgets(
            cw.GraphWidget(title="Call volume (requests / 5 min)", left=[calls], width=8),
            cw.GraphWidget(title="Error rate (5xx %)", left=[error_rate], width=8),
            cw.GraphWidget(title="Latency p95 (s)", left=[p95], width=8),
            cw.AlarmStatusWidget(title="Alarms", alarms=alarms, width=24))

        # ---- CI: GitHub Actions deploys through OIDC (no long-lived keys) -----------------------------------
        provider_arn = f"arn:aws:iam::{self.account}:oidc-provider/token.actions.githubusercontent.com"
        if console_mode:  # native CloudFormation resource (no Lambda), created only if the parameter says so
            make_oidc = CfnCondition(self, "MakeGitHubOidc", expression=Fn.condition_equals(p_oidc, "yes"))
            iam.CfnOIDCProvider(self, "GitHubOidcProvider", url="https://token.actions.githubusercontent.com",
                                client_id_list=["sts.amazonaws.com"],
                                thumbprint_list=["6938fd4d98bab03faadb97b34396831e3780aea1",
                                                 "1c58a3a8518e8759bf075b76b750d4f2df264fcd"]
                                ).cfn_options.condition = make_oidc
        elif create_github_oidc:
            provider_arn = iam.OpenIdConnectProvider(self, "GitHubOidc", url="https://token.actions.githubusercontent.com",
                                                     client_ids=["sts.amazonaws.com"]).open_id_connect_provider_arn
        ci_role = iam.Role(self, "CiRole", role_name="claimsense-github-ci", max_session_duration=Duration.hours(1),
                           assumed_by=iam.WebIdentityPrincipal(provider_arn, conditions={
                               "StringEquals": {"token.actions.githubusercontent.com:aud": "sts.amazonaws.com"},
                               "StringLike": {"token.actions.githubusercontent.com:sub": f"repo:{github_repo}:ref:refs/heads/main"}}))
        repo.grant_pull_push(ci_role)
        ci_role.add_to_policy(iam.PolicyStatement(actions=["ecr:GetAuthorizationToken"], resources=["*"]))
        ci_role.add_to_policy(iam.PolicyStatement(actions=["ecs:UpdateService", "ecs:DescribeServices"],
                                                  resources=[api.service_arn, door.service_arn]))

        # ---- outputs -----------------------------------------------------------------------------------------
        for name, value in {"AppUrl": f"https://{dist.distribution_domain_name}", "EcrRepositoryUri": repo.repository_uri,
                            "UserPoolId": pool.user_pool_id, "UserPoolClientId": client.user_pool_client_id,
                            "CognitoIssuer": issuer, "ClusterName": cluster.cluster_name,
                            "ApiServiceName": api.service_name, "DoorServiceName": door.service_name,
                            "CiRoleArn": ci_role.role_arn, "OpenAiSecretName": openai_secret.secret_name,
                            "DashboardName": "ClaimSense"}.items():
            CfnOutput(self, name, value=value)
