# Start one ClaimSense service locally without Docker, from any folder.
#   powershell -ExecutionPolicy Bypass -File scripts\run_local.ps1 door   # terminal 1 (port 8001)
#   powershell -ExecutionPolicy Bypass -File scripts\run_local.ps1 api    # terminal 2 (port 8000)
# Uses the project's .venv directly (no activation) and reads OPENAI_API_KEY from this project's .env.
param([ValidateSet("api", "door")][string]$Service = "api")

$root = Split-Path -Parent $PSScriptRoot
Set-Location $root
$python = Join-Path $root ".venv\Scripts\python.exe"
if (-not (Test-Path $python)) {
    Write-Error "No .venv in $root. Create it: python -m venv .venv; .venv\Scripts\python -m pip install -e "".[dev]"""
    exit 1
}

if ($Service -eq "door") {
    & $python -m uvicorn claimsense.door.app:app --factory --port 8001
    exit $LASTEXITCODE
}

$envFile = Join-Path $root ".env"
$line = if (Test-Path $envFile) { Get-Content $envFile | Where-Object { $_ -match '^OPENAI_API_KEY=' } | Select-Object -First 1 }
if ($line) {
    $env:OPENAI_API_KEY = ($line -split '=', 2)[1].Trim().Trim('"', "'")
} else {
    Write-Warning "OPENAI_API_KEY not found in ${envFile}: recommendations will come from the labelled fallback (FLAG)."
}
$env:CLAIMSENSE_DOOR_URL = "http://localhost:8001"
& $python -m uvicorn claimsense.api.app:app --factory --port 8000
exit $LASTEXITCODE
