#requires -Version 5.1
<#
.SYNOPSIS
  Install (or reinstall) the 30-minute B4Pool wake task.

.DESCRIPTION
  Creates a per-user scheduled task named B4Pool-Agent-Wake.  The first run is
  about 25 minutes after this script is executed, then every 30 minutes for
  five hours.  The task runs only while the user is logged on.

  To pause:    Disable-ScheduledTask -TaskName B4Pool-Agent-Wake
  To resume:   Enable-ScheduledTask  -TaskName B4Pool-Agent-Wake
  To remove:   Unregister-ScheduledTask -TaskName B4Pool-Agent-Wake -Confirm:$false
#>
[CmdletBinding()]
param(
    [int]$StartInMinutes = 25,
    [int]$IntervalMinutes = 30,
    [int]$DurationHours = 5,
    [string]$TaskName = "B4Pool-Agent-Wake"
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$root = $root.TrimEnd('\')
$script = Join-Path $PSScriptRoot "wake-pool-agent.ps1"
if (-not (Test-Path $script)) {
    throw "wake-pool-agent.ps1 not found: $script"
}

$start = (Get-Date).AddMinutes($StartInMinutes)
$trigger = New-ScheduledTaskTrigger `
    -Once `
    -At $start `
    -RepetitionInterval (New-TimeSpan -Minutes $IntervalMinutes) `
    -RepetitionDuration (New-TimeSpan -Hours $DurationHours)

$action = New-ScheduledTaskAction `
    -Execute "powershell.exe" `
    -Argument "-NoProfile -ExecutionPolicy Bypass -File `"$script`"" `
    -WorkingDirectory $root

$settings = New-ScheduledTaskSettingsSet `
    -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries `
    -StartWhenAvailable `
    -ExecutionTimeLimit (New-TimeSpan -Minutes 25) `
    -MultipleInstances IgnoreNew

$principal = New-ScheduledTaskPrincipal `
    -UserId "$env:USERDOMAIN\$env:USERNAME" `
    -LogonType Interactive `
    -RunLevel Limited

Register-ScheduledTask `
    -TaskName $TaskName `
    -Action $action `
    -Trigger $trigger `
    -Settings $settings `
    -Principal $principal `
    -Description "Wake an OpenCode session every 30 minutes to maintain the 910B4 pool." `
    -Force | Out-Null

$task = Get-ScheduledTask -TaskName $TaskName
$info = Get-ScheduledTaskInfo -TaskName $TaskName
Write-Host "Installed task: $TaskName"
Write-Host "  start:    $($start.ToString('yyyy-MM-dd HH:mm:ss'))"
Write-Host "  interval: $IntervalMinutes min, duration $DurationHours h"
Write-Host "  action:   powershell.exe -File `"$script`""
Write-Host "  state:    $($task.State)"
Write-Host "  next run: $($info.NextRunTime)"
Write-Host ""
Write-Host "Test now:  Start-ScheduledTask -TaskName $TaskName"
Write-Host "Inspect:   Get-ScheduledTaskInfo -TaskName $TaskName"
Write-Host "Logs:      $root\ops\logs"
