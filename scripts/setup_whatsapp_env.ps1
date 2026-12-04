# Sets up AutoPrint's WhatsApp settings in .env (used by scripts\whatsapp_local.py and scripts\set_vercel_env.py).
# Secrets are typed here, hidden, and written only to the git-ignored .env. Nothing secret is printed.
# Running it again makes a NEW verify token: paste the new one into Meta's webhook form too.
# Usage (PowerShell, from F:\Projects\AutoPrint-V4):  powershell -ExecutionPolicy Bypass -File scripts\setup_whatsapp_env.ps1
param([switch]$TokenOnly)   # -TokenOnly: replace only the access token (keeps the verify token Meta already checked)
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$envPath = Join-Path $root ".env"

# 1. Install the Cloudflare tunnel tool if missing
if (-not (Get-Command cloudflared -ErrorAction SilentlyContinue)) {
    Write-Host "Installing cloudflared..."
    winget install --id Cloudflare.cloudflared -e --accept-source-agreements --accept-package-agreements
} else {
    Write-Host "cloudflared is already installed."
}

function Read-Secret($prompt) {
    $s = Read-Host -Prompt $prompt -AsSecureString
    $b = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($s)
    try { return [Runtime.InteropServices.Marshal]::PtrToStringBSTR($b).Trim() }
    finally { [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($b) }
}

if ($TokenOnly) {
    $token = Read-Secret "Paste the NEW access token (WhatsApp > API Setup > Generate token, or your system user token)"
    if (-not $token.StartsWith("EAA")) { throw "That does not look like a Meta access token (it starts with EAA)." }
    $lines = [IO.File]::ReadAllLines($envPath)
    $hit = $false
    $out = foreach ($line in $lines) { if ($line -like "AUTOPRINT_V4_WHATSAPP_ACCESS_TOKEN=*") { $hit = $true; "AUTOPRINT_V4_WHATSAPP_ACCESS_TOKEN=$token" } else { $line } }
    if (-not $hit) { $out = @($out) + "AUTOPRINT_V4_WHATSAPP_ACCESS_TOKEN=$token" }
    [IO.File]::WriteAllLines($envPath, $out, (New-Object Text.UTF8Encoding($false)))
    Write-Host "Done. Only the access token was replaced in .env; nothing changes in Meta (same verify token, same Callback URL)."
    Write-Host "Live site: run scripts\set_vercel_env.py --keep-maintenance-token, redeploy, then scripts\ap_remote.py status should say 'access token OK'."
    Write-Host "Local runner (testing only): restart scripts\whatsapp_local.py."
    exit 0
}

# 2. Collect values
$number = (Read-Host -Prompt "WhatsApp number, digits with country code (WhatsApp > API Setup > From)") -replace "[^0-9]", ""
$pnid   = (Read-Host -Prompt "Phone number ID (WhatsApp > API Setup, under the From number)") -replace "[^0-9]", ""
if ($number.Length -lt 8 -or $number.Length -gt 15 -or $pnid.Length -lt 5) { throw "The number or the Phone number ID does not look right." }
$appSecret = Read-Secret "Paste App secret (Meta app > App settings > Basic > Show)"
$token     = Read-Secret "Paste access token (WhatsApp > API Setup > Generate token)"
$bytes = New-Object byte[] 32
[Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
$verify = ([BitConverter]::ToString($bytes) -replace "-", "").ToLower()

$values = [ordered]@{
    "AUTOPRINT_V4_WHATSAPP_NUMBER"          = $number
    "AUTOPRINT_V4_WHATSAPP_PHONE_NUMBER_ID" = $pnid
    "AUTOPRINT_V4_WHATSAPP_APP_SECRET"      = $appSecret
    "AUTOPRINT_V4_WHATSAPP_ACCESS_TOKEN"    = $token
    "AUTOPRINT_V4_WHATSAPP_VERIFY_TOKEN"    = $verify
}

# 3. Update .env: replace existing keys, append missing ones, keep everything else
$lines = @()
if (Test-Path $envPath) {
    Copy-Item $envPath "$envPath.bak" -Force
    $lines = [IO.File]::ReadAllLines($envPath)
}
$out = New-Object System.Collections.Generic.List[string]
$done = @{}
foreach ($line in $lines) {
    $key = ($line -split "=", 2)[0].Trim()
    if ($values.Contains($key)) { $out.Add("$key=$($values[$key])"); $done[$key] = $true }
    else { $out.Add($line) }
}
foreach ($k in $values.Keys) { if (-not $done[$k]) { $out.Add("$k=$($values[$k])") } }
[IO.File]::WriteAllLines($envPath, $out, (New-Object Text.UTF8Encoding($false)))
Remove-Item "$envPath.bak" -Force -ErrorAction SilentlyContinue

# 4. Hand over the verify token via clipboard only
Set-Clipboard -Value $verify
Write-Host ""
Write-Host "Done. .env updated with 5 WhatsApp settings."
Write-Host "The verify token is now on your clipboard. Paste it into Meta's webhook 'Verify token' box later."
Write-Host "(If you copy something else first, it is also saved in .env as AUTOPRINT_V4_WHATSAPP_VERIFY_TOKEN.)"
