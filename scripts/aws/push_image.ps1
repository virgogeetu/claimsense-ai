# Build the ClaimSense image and push it to the stack's ECR repository as :latest and :<timestamp>.
#   powershell -ExecutionPolicy Bypass -File scripts\aws\push_image.ps1 -Region eu-west-2
param([Parameter(Mandatory)][string]$Region, [string]$Repository = "claimsense")
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$account = aws sts get-caller-identity --query Account --output text
$registry = "$account.dkr.ecr.$Region.amazonaws.com"
aws ecr get-login-password --region $Region | docker login --username AWS --password-stdin $registry
if ($LASTEXITCODE -ne 0) { throw "docker login to $registry failed" }
$stamp = Get-Date -Format "yyyyMMdd-HHmmss"
docker build --platform linux/amd64 -t "claimsense:$stamp" $root
if ($LASTEXITCODE -ne 0) { throw "docker build failed" }
foreach ($tag in @($stamp, "latest")) {
    docker tag "claimsense:$stamp" "$registry/${Repository}:$tag"
    docker push "$registry/${Repository}:$tag"
    if ($LASTEXITCODE -ne 0) { throw "docker push failed for $tag" }
}
Write-Host "Pushed $registry/${Repository}:latest (also :$stamp)."
