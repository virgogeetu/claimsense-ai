# Copy OPENAI_API_KEY from this project's .env into Secrets Manager (claimsense/openai-api-key).
# The key is passed through a temp file, never on the command line, and is not printed.
#   powershell -ExecutionPolicy Bypass -File scripts\aws\set_openai_secret.ps1 -Region eu-west-2
param([Parameter(Mandatory)][string]$Region, [string]$SecretId = "claimsense/openai-api-key")
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$line = Get-Content (Join-Path $root ".env") | Where-Object { $_ -match '^OPENAI_API_KEY=' } | Select-Object -First 1
if (-not $line) { throw "OPENAI_API_KEY not found in $root\.env" }
$tmp = New-TemporaryFile
try {
    [IO.File]::WriteAllText($tmp, ($line -split '=', 2)[1].Trim().Trim('"', "'"))
    aws secretsmanager put-secret-value --region $Region --secret-id $SecretId --secret-string "file://$tmp" | Out-Null
    Write-Host "Stored the OpenAI key in $SecretId ($Region)."
} finally { Remove-Item $tmp -Force }
