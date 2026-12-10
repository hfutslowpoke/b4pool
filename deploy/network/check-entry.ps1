#requires -Version 5.1
<#
.SYNOPSIS
  Verify a B4Pool HTTPS entry from Windows.

.DESCRIPTION
  Uses curl.exe (included with Windows 10/11) to check /healthz, the public
  status endpoint, and optionally /v1/whoami.  The Token is sent only to the
  whoami endpoint and is never printed.

.EXAMPLE
  .\deploy\network\check-entry.ps1 -Url https://pool.example.com/pool

.EXAMPLE
  .\deploy\network\check-entry.ps1 -Url https://pool.lan -CaFile .\ca.crt -Token b4p_...
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)]
    [string]$Url,
    [string]$Token = "",
    [string]$CaFile = "",
    [switch]$Insecure
)

$ErrorActionPreference = "Stop"
if (-not (Get-Command curl.exe -ErrorAction SilentlyContinue)) {
    throw "curl.exe not found; install curl or use WSL/Linux check-entry.sh"
}

$base = $Url.TrimEnd('/')
$opts = @("-fsS", "--max-time", "20")
if ($CaFile) {
    # Windows curl.exe uses Schannel; a private CA usually has no revocation
    # endpoint, so disable revocation checking for this explicit CA.
    $opts += @("--cacert", $CaFile, "--ssl-no-revoke")
}
if ($Insecure) {
    $opts += "-k"
}

Write-Host "== healthz: $base/healthz"
& curl.exe @opts "$base/healthz"
if ($LASTEXITCODE -ne 0) { throw "healthz failed" }
Write-Host ""

Write-Host "== public status: $base/v1/public/status"
& curl.exe @opts "$base/v1/public/status"
if ($LASTEXITCODE -ne 0) { throw "public status failed" }
Write-Host ""

if ($Token) {
    Write-Host "== whoami: $base/v1/whoami"
    & curl.exe @opts -H "Authorization: Bearer $Token" "$base/v1/whoami"
    if ($LASTEXITCODE -ne 0) { throw "whoami failed" }
    Write-Host ""
}

Write-Host "entry check passed"
