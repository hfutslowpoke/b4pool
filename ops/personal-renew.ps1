#requires -Version 5.1
<#
.SYNOPSIS
  Check (and optionally renew) B-route personal Notebook slots from Windows.

.DESCRIPTION
  Runs kit/personal/renew_due.py inside WSL as the pool user.  The default is
  a read-only check; add -Apply to actually replace due live Notebooks.

  This wrapper does not install a scheduled task.  Add it to Task Scheduler
  only after a manual -DryRun succeeds, and only if replacing personal leases
  unattended is acceptable in your environment.

.PARAMETER DryRun
  Only print which slots are due (default behavior when -Apply is absent).

.PARAMETER Apply
  Actually renew due slots.  This drains and replaces each selected Notebook.

.PARAMETER Threshold
  Renew when fewer than this many minutes remain.

.PARAMETER Max
  Maximum number of slots to renew in one run.

.PARAMETER Slot
  Restrict to one or more slot names.

.PARAMETER ConfigDir
  WSL config directory containing pool.json and the venv.  Default is the
  public convention; use /home/b4pool/.config/b4pool/lab for a custom env.
#>
[CmdletBinding()]
param(
    [switch]$DryRun,
    [switch]$Apply,
    [int]$Threshold = 60,
    [int]$Max = 2,
    [string[]]$Slot = @(),
    [string]$ConfigDir = "/home/b4pool/.config/b4pool/default"
)

$ErrorActionPreference = "Stop"
if ($DryRun -and $Apply) {
    throw "Use either -DryRun or -Apply, not both."
}
$actuallyApply = $Apply -and -not $DryRun

$root = Split-Path -Parent $PSScriptRoot
$root = $root.TrimEnd('\')
$wslRoot = "/mnt/c/" + (($root.Substring(3)) -replace '\\', '/')
$venv = "$ConfigDir/.venv/bin/python"
$script = "$wslRoot/kit/personal/renew_due.py"

$arguments = @("--home", "$ConfigDir", "--threshold", "$Threshold", "--max", "$Max")
if ($actuallyApply) {
    $arguments += "--apply"
} else {
    $arguments += "--dry-run"
}
foreach ($name in $Slot) {
    $arguments += @("--slot", $name)
}

$logDir = Join-Path $PSScriptRoot "logs"
New-Item -ItemType Directory -Force -Path $logDir | Out-Null
$log = Join-Path $logDir ("personal-renew-{0}.log" -f (Get-Date -Format "yyyyMMdd-HHmmss"))

$command = "cd '$wslRoot' && runuser -u b4pool -- '$venv' '$script' " + ($arguments -join ' ')
Write-Host "[personal-renew] $command"
$errFile = [System.IO.Path]::GetTempFileName()
$code = 1
$previous = $ErrorActionPreference
$ErrorActionPreference = "SilentlyContinue"
try {
    $output = & wsl.exe -d Ubuntu-22.04 -u root -- bash -lc $command 2> $errFile
    $code = $LASTEXITCODE
} finally {
    $ErrorActionPreference = $previous
}
$output | Tee-Object -FilePath $log
# WSL prints a NAT/localhost-proxy warning on some hosts; keep it out of the
# report but keep real tool stderr.
if (Test-Path -LiteralPath $errFile) {
    Get-Content -LiteralPath $errFile -ErrorAction SilentlyContinue |
        Where-Object { "$_" -notmatch 'localhost' } |
        Tee-Object -FilePath $log -Append
    Remove-Item -LiteralPath $errFile -Force -ErrorAction SilentlyContinue
}
if (-not $actuallyApply) {
    Write-Host "[personal-renew] dry-run only; add -Apply to renew"
}
Write-Host "[personal-renew] log: $log"
exit $code
