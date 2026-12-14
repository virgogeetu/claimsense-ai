# Put a new OpenAI API key into THIS project's .env, typed at a hidden prompt (not echoed, not in history).
#   powershell -ExecutionPolicy Bypass -File C:\Users\manis\OneDrive\Documents\geetu\claims-copilot-capstone\scripts\set_openai_key.ps1
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$envFile = Join-Path $root ".env"
$secure = Read-Host -AsSecureString "Paste the new OpenAI API key (sk-...)"
$key = [Runtime.InteropServices.Marshal]::PtrToStringAuto([Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure)).Trim()
if (-not $key.StartsWith("sk-") -or $key -match '\s') { throw "That doesn't look like an OpenAI key (should start with sk- and have no spaces)." }
$lines = if (Test-Path $envFile) { @(Get-Content $envFile | Where-Object { $_ -notmatch '^\s*OPENAI_API_KEY\s*=' }) } else { @() }
$lines += "OPENAI_API_KEY=$key"
[IO.File]::WriteAllLines($envFile, [string[]]$lines)
$key = $null
Write-Host "Saved the key to $envFile (other lines kept)."
