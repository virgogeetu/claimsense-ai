# Create the three synthetic users in the Cognito pool and put each in its role group.
# You type each password at a hidden prompt (12+ chars, with a symbol); it is not echoed or stored.
#   powershell -ExecutionPolicy Bypass -File scripts\aws\create_users.ps1 -Region eu-west-2 -UserPoolId <UserPoolId output>
param([Parameter(Mandatory)][string]$Region, [Parameter(Mandatory)][string]$UserPoolId)
$ErrorActionPreference = "Stop"
$users = @(@{ Name = "adj-001"; Group = "ADJUSTER" }, @{ Name = "adj-002"; Group = "ADJUSTER" },
           @{ Name = "sup-001"; Group = "SUPERVISOR" })
foreach ($u in $users) {
    $exists = aws cognito-idp admin-get-user --region $Region --user-pool-id $UserPoolId --username $u.Name 2>$null
    if (-not $exists) {
        aws cognito-idp admin-create-user --region $Region --user-pool-id $UserPoolId --username $u.Name `
            --message-action SUPPRESS | Out-Null
    }
    $secure = Read-Host -AsSecureString "Password for $($u.Name)"
    $plain = [Runtime.InteropServices.Marshal]::PtrToStringAuto([Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure))
    $tmp = New-TemporaryFile
    try {
        # Password goes through a JSON file so it never appears on the command line.
        @{ UserPoolId = $UserPoolId; Username = $u.Name; Password = $plain; Permanent = $true } |
            ConvertTo-Json | Set-Content -Encoding ascii $tmp
        aws cognito-idp admin-set-user-password --region $Region --cli-input-json "file://$tmp" | Out-Null
    } finally { Remove-Item $tmp -Force; $plain = $null }
    aws cognito-idp admin-add-user-to-group --region $Region --user-pool-id $UserPoolId --username $u.Name `
        --group-name $u.Group | Out-Null
    Write-Host "$($u.Name): ready, group $($u.Group)"
}
