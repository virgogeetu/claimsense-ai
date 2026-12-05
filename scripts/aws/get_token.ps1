# Sign a Cognito user in and save their access token (valid 1 hour) to .local\token-<user>.txt.
# Also copies it to the clipboard, ready to paste into the ClaimSense UI.
#   powershell -ExecutionPolicy Bypass -File scripts\aws\get_token.ps1 -Region eu-west-2 -ClientId <UserPoolClientId> -User adj-001
param([Parameter(Mandatory)][string]$Region, [Parameter(Mandatory)][string]$ClientId,
      [Parameter(Mandatory)][string]$User)
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$secure = Read-Host -AsSecureString "Password for $User"
$plain = [Runtime.InteropServices.Marshal]::PtrToStringAuto([Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure))
$tmp = New-TemporaryFile
try {
    @{ AuthFlow = "USER_PASSWORD_AUTH"; ClientId = $ClientId; AuthParameters = @{ USERNAME = $User; PASSWORD = $plain } } |
        ConvertTo-Json | Set-Content -Encoding ascii $tmp
    $token = aws cognito-idp initiate-auth --region $Region --cli-input-json "file://$tmp" `
        --query "AuthenticationResult.AccessToken" --output text
} finally { Remove-Item $tmp -Force; $plain = $null }
if (-not $token -or $token -eq "None") { throw "Sign-in did not return a token (MFA or a new-password challenge?)" }
$out = Join-Path $root ".local\token-$User.txt"
New-Item -ItemType Directory -Force (Split-Path $out) | Out-Null
Set-Content -Encoding ascii -NoNewline $out $token
Set-Clipboard $token
Write-Host "Saved to $out and copied to the clipboard (valid 1 hour)."
