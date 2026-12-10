#requires -Version 5.1
<#
.SYNOPSIS
  Deterministic maintenance for the 910B4 pool.

.DESCRIPTION
  Checks every slot, rotates 2h slots when less than 60 minutes remain and
  10h slots when less than 90 minutes remain.  A rotation drains the slot,
  waits for its jobs, stops the old Notebook, creates a new one, probes the
  real board id, rejects duplicates and registers the slot again.

  Run this from the repository root or let wake-pool-agent.ps1 call it.

.PARAMETER Mode
  Check   - report only
  Routine - rotate due slots (default)
  Add     - try to add one extra card (cooldown applies)

.PARAMETER NoRotate10h
  Never rotate the long-lease slots.

.PARAMETER MaxRotations
  Maximum number of slots rotated in one run (default 2).

.PARAMETER Force
  Rotate every slot even if its lease is still long.
#>
[CmdletBinding()]
param(
    [ValidateSet("Check", "Routine", "Add")]
    [string]$Mode = "Routine",
    [switch]$NoRotate10h,
    [int]$MaxRotations = 2,
    [switch]$Force
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$root = $root.TrimEnd('\')
$wslRoot = "/mnt/c/" + (($root.Substring(3)) -replace '\\', '/')
$venv = "/home/b4pool/.config/b4pool/default/.venv/bin/python"
$logDir = Join-Path $PSScriptRoot "logs"
$stateDir = Join-Path $PSScriptRoot "state"
New-Item -ItemType Directory -Force -Path $logDir, $stateDir | Out-Null

$stamp = Get-Date -Format "yyyyMMdd-HHmmss"
$logJson = Join-Path $logDir "maintenance-$stamp.json"
$logMd = Join-Path $logDir "maintenance-$stamp.md"

function Write-Log {
    param([string]$Message)
    Write-Host "[maintain] $Message"
}

function Invoke-WslStdout {
    param([string[]]$Arguments)
    $previous = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    try {
        $output = & wsl.exe @Arguments 2>$null
    } finally {
        $ErrorActionPreference = $previous
    }
    return (($output | Out-String).Trim())
}

function Invoke-WslAll {
    param([string[]]$Arguments)
    $previous = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    try {
        $output = & wsl.exe @Arguments 2>&1
    } finally {
        $ErrorActionPreference = $previous
    }
    return (($output | Out-String).Trim())
}

function Get-PoolInfo {
    $text = Invoke-WslStdout -Arguments @(
        "-d", "Ubuntu-22.04", "-u", "root", "--",
        "python3", "$wslRoot/ops/wsl/pool_info.py"
    )
    if (-not $text) {
        throw "pool_info.py returned no output (is WSL running?)"
    }
    return ($text | ConvertFrom-Json)
}

function Invoke-WslResult {
    param(
        [string]$Command,
        [string]$Label
    )
    Write-Log $Label
    Write-Log $Command
    $text = Invoke-WslAll -Arguments @(
        "-d", "Ubuntu-22.04", "-u", "root", "--", "bash", "-lc", $Command
    )
    $resultLine = ($text -split "`r?`n" | Where-Object { $_ -match '^RESULT ' } | Select-Object -Last 1)
    if ($resultLine) {
        $json = $resultLine.Substring(7)
        try {
            return ($json | ConvertFrom-Json)
        } catch {
            Write-Log "could not parse RESULT JSON: $json"
        }
    }
    return [pscustomobject]@{
        ok = $false
        error = $text
    }
}

function Invoke-Rotation {
    param(
        [string]$Slot,
        [switch]$ForceSlot
    )
    $arguments = "$wslRoot/ops/wsl/rotate_slot.py $Slot --wait-jobs 600 --attempts 2"
    if ($ForceSlot) {
        $arguments += " --force"
    }
    $command = "timeout 900 runuser -u b4pool -- $venv $arguments"
    $result = Invoke-WslResult -Command $command -Label "rotate $Slot"
    if (-not ($result.PSObject.Properties.Name -contains "slot")) {
        $result | Add-Member -NotePropertyName slot -NotePropertyValue $Slot -Force
    }
    return $result
}

function Invoke-AddCard {
    $command = "timeout 900 runuser -u b4pool -- $venv $wslRoot/ops/wsl/add_card.py --ttl 120 --max-accounts 3 --cooldown-min 90"
    return Invoke-WslResult -Command $command -Label "try to add one card"
}

$actions = New-Object System.Collections.ArrayList
$errors = New-Object System.Collections.ArrayList
$info = $null
$due = @()

try {
    $info = Get-PoolInfo
    if ($null -ne $info.snapshot_at) {
        Write-Log ("snapshot at " + [DateTimeOffset]::FromUnixTimeSeconds([int64]$info.snapshot_at).ToLocalTime().ToString("HH:mm:ss"))
    } else {
        Write-Log "snapshot timestamp unavailable"
    }
    foreach ($slot in $info.slots) {
        Write-Log ("{0,-6} state={1,-12} ttl={2,3}m remaining={3,7}m board={4} account={5}" -f `
            $slot.slot, $slot.state, $slot.ttl_minutes, $slot.remaining_min, $slot.board, $slot.account)
    }
    foreach ($job in $info.jobs) {
        Write-Log ("job {0}/{1} phase={2} slot={3}" -f $job.owner, $job.job, $job.phase, $job.slot)
    }

    if ($Mode -eq "Routine") {
        foreach ($slot in $info.slots) {
            if ($null -eq $slot.expires_at) { continue }
            if ($slot.token_expired) { continue }
            if ($slot.ttl_minutes -le 0) { continue }
            if ($NoRotate10h -and $slot.ttl_minutes -gt 180) { continue }
            if (-not $slot.env_exists) { continue }

            $remaining = [double]($slot.expires_at - $info.now) / 60.0
            $threshold = 90.0
            if ($slot.ttl_minutes -le 180) {
                $threshold = 60.0
            }
            $isDue = $remaining -lt $threshold
            $forceSlot = $false
            if (@("offline", "invalid", "expired") -contains $slot.state) {
                $isDue = $true
                $forceSlot = $true
            }
            if ($slot.drain -and $slot.env_exists) {
                $isDue = $true
                $forceSlot = $true
            }
            if ($Force) {
                $isDue = $true
                $forceSlot = $true
            }
            if ($isDue) {
                $due += [pscustomobject]@{
                    slot      = $slot.slot
                    remaining = [math]::Round($remaining, 1)
                    ttl       = $slot.ttl_minutes
                    state     = $slot.state
                    force     = $forceSlot
                }
            }
        }

        $due = @($due | Sort-Object remaining)
        $count = 0
        foreach ($item in $due) {
            if ($count -ge $MaxRotations) {
                Write-Log "rotation budget reached ($MaxRotations); remaining slots wait for the next wake"
                break
            }
            $count += 1
            $result = Invoke-Rotation -Slot $item.slot -ForceSlot:([bool]$item.force)
            [void]$actions.Add([pscustomobject]@{ type = "rotate"; slot = $item.slot; result = $result })
            if (-not $result.ok) {
                [void]$errors.Add("rotate $($item.slot): $($result.error)")
            }
        }
    }
    elseif ($Mode -eq "Add") {
        $result = Invoke-AddCard
        [void]$actions.Add([pscustomobject]@{ type = "add"; result = $result })
        if (-not $result.ok -and -not $result.skipped) {
            [void]$errors.Add("add card: $($result.error)")
        }
    }

    if ($actions.Count -gt 0) {
        try {
            $info = Get-PoolInfo
            Write-Log "refreshed pool state after actions"
        } catch {
            Write-Log "post-action refresh failed: $($_.Exception.Message)"
        }
    }
}
catch {
    [void]$errors.Add($_.Exception.Message)
    Write-Log ("ERROR: " + $_.Exception.Message)
}

$report = [ordered]@{
    at      = (Get-Date).ToString("o")
    mode    = $Mode
    ok      = ($errors.Count -eq 0)
    due     = $due
    actions = @($actions)
    errors  = @($errors)
    slots   = @()
    jobs    = @()
}
if ($null -ne $info) {
    $report.slots = @($info.slots)
    $report.jobs = @($info.jobs)
}

$json = $report | ConvertTo-Json -Depth 12
$json | Set-Content -Path $logJson -Encoding UTF8
$modeState = Join-Path $stateDir ("last-maintenance-" + $Mode + ".json")
$json | Set-Content -Path $modeState -Encoding UTF8
if ($Mode -eq "Routine" -or -not (Test-Path (Join-Path $stateDir "last-maintenance.json"))) {
    $json | Set-Content -Path (Join-Path $stateDir "last-maintenance.json") -Encoding UTF8
}

$lines = New-Object System.Collections.ArrayList
[void]$lines.Add("# 910B4 pool maintenance - $($report.at)")
[void]$lines.Add("")
[void]$lines.Add("Mode: **$Mode**  ")
[void]$lines.Add("Result: **$(if ($report.ok) { 'OK' } else { 'ATTENTION' })**")
[void]$lines.Add("")
[void]$lines.Add("## Slots")
[void]$lines.Add("")
[void]$lines.Add("| Slot | State | TTL | Remaining | Board | Account |")
[void]$lines.Add("|---|---|---:|---:|---|---|")
foreach ($slot in $report.slots) {
    [void]$lines.Add("| ``$($slot.slot)`` | $($slot.state) | $($slot.ttl_minutes)m | $($slot.remaining_min)m | ``$($slot.board)`` | $($slot.account) |")
}
[void]$lines.Add("")
[void]$lines.Add("## Active jobs")
[void]$lines.Add("")
if ($report.jobs.Count -eq 0) {
    [void]$lines.Add("None.")
} else {
    [void]$lines.Add("| Owner | Job | Phase | Slot |")
    [void]$lines.Add("|---|---|---|---|")
    foreach ($job in $report.jobs) {
        [void]$lines.Add("| $($job.owner) | ``$($job.job)`` | $($job.phase) | $($job.slot) |")
    }
}
[void]$lines.Add("")
[void]$lines.Add("## Actions")
[void]$lines.Add("")
if ($report.actions.Count -eq 0) {
    [void]$lines.Add("No action was needed.")
} else {
    foreach ($action in $report.actions) {
        [void]$lines.Add("- ``$($action.type)`` $($action.slot): ok=$($action.result.ok) $($action.result.error)")
    }
}
[void]$lines.Add("")
[void]$lines.Add("## Errors")
[void]$lines.Add("")
if ($report.errors.Count -eq 0) {
    [void]$lines.Add("None.")
} else {
    foreach ($err in $report.errors) {
        [void]$lines.Add("- $err")
    }
}
$lines | Set-Content -Path $logMd -Encoding UTF8

Write-Output $json
if ($errors.Count -gt 0) {
    exit 1
}
exit 0
