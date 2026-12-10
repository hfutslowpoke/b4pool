#requires -Version 5.1
<#
.SYNOPSIS
  Wake an OpenCode maintenance session for the 910B4 pool.

.DESCRIPTION
  This is the entry point used by the Windows scheduled task.  It first runs
  the deterministic maintenance script, then starts a headless OpenCode session
  (the "wake") that reads the report, fixes exceptions and optionally tries to
  add one extra card.

  The agent is intentionally restricted by opencode.json:
    * it may edit only files under ops/;
    * git push, recursive deletes and shutdown commands are denied;
    * questions and subagents are denied, so it cannot block waiting for input.

.PARAMETER SkipMaintenance
  Do not run pool-maintain.ps1 first.

.PARAMETER MaintenanceOnly
  Run the deterministic maintenance and exit without waking the agent.

.PARAMETER Model
  OpenCode model used for the wake session.

.PARAMETER TimeoutMinutes
  Informational; the scheduled task's execution time limit enforces the real cap.
#>
[CmdletBinding()]
param(
    [switch]$SkipMaintenance,
    [switch]$MaintenanceOnly,
    [string]$Model = "opencode-go/deepseek-v4.1-flash",
    [int]$TimeoutMinutes = 25
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$root = $root.TrimEnd('\')
$logDir = Join-Path $PSScriptRoot "logs"
$stateDir = Join-Path $PSScriptRoot "state"
New-Item -ItemType Directory -Force -Path $logDir, $stateDir | Out-Null

$stamp = Get-Date -Format "yyyyMMdd-HHmmss"
$wakeLog = Join-Path $logDir "wake-$stamp.log"
$wakeReport = Join-Path $logDir "wake-$stamp-summary.md"
$agentReport = Join-Path $logDir "wake-$stamp.md"
$lastMaintenance = Join-Path $stateDir "last-maintenance.json"

$maintenanceExit = 0
$maintenanceText = ""
if (-not $SkipMaintenance) {
    Write-Host "[wake] running deterministic maintenance"
    $maintenanceText = (& (Join-Path $PSScriptRoot "pool-maintain.ps1") -Mode Routine 2>&1 | Out-String)
    $maintenanceExit = $LASTEXITCODE
    $maintenanceText | Set-Content -Path (Join-Path $logDir "wake-$stamp-maintenance.log") -Encoding UTF8
    Write-Host "[wake] maintenance exit=$maintenanceExit"
}

if ($MaintenanceOnly) {
    $record = [ordered]@{
        at              = (Get-Date).ToString("o")
        maintenanceExit = $maintenanceExit
        agentExit       = $null
        mode            = "maintenance-only"
    }
    $record | ConvertTo-Json | Set-Content -Path (Join-Path $stateDir "last-wake.json") -Encoding UTF8
    exit $maintenanceExit
}

$summary = "maintenance report unavailable"
if (Test-Path $lastMaintenance) {
    try {
        $m = Get-Content $lastMaintenance -Raw -Encoding UTF8 | ConvertFrom-Json
        $slotText = @($m.slots | ForEach-Object {
            "$($_.slot)=$($_.state),rem=$($_.remaining_min)m,board=$($_.board),acct=$($_.account)"
        }) -join "; "
        $jobText = @($m.jobs | ForEach-Object {
            "$($_.owner)/$($_.job):$($_.phase)@$($_.slot)"
        }) -join "; "
        if (-not $jobText) { $jobText = "none" }
        $errorText = @($m.errors) -join " | "
        if (-not $errorText) { $errorText = "none" }
        $summary = "slots: $slotText`njobs: $jobText`nerrors: $errorText"
    } catch {
        $summary = "could not parse last-maintenance.json: $($_.Exception.Message)"
    }
}

$prompt = @"
你是 910B4 资源池的自动维护会话，由 Windows 计划任务在无人值守时唤醒。工作目录：$root

确定性维护刚刚跑完：exit=$maintenanceExit，报告 $lastMaintenance。
当前摘要：
$summary

先读 ops/CONTEXT.md（这是你的持久上下文，不是聊天记录），再读 ops/README.md、docs/MAINTAINER.md、docs/USER.md、client/README.md，然后读 ops/logs 下最新的维护日志。
如果 CONTEXT.md 与实时状态不一致，以 pool_info.py / last-maintenance.json 为准，并在报告里注明。

任务：
1. 如果 Routine 已经成功轮换，不要重复轮换同一个槽位。
2. 如果报告有错误（create/probe/register/open 失败、槽位 offline/expired、作业卡住），按 ops/README.md 诊断并修复；只通过 ops/wsl 下的脚本操作，不要手工改 pool.json 结构。
3. 如果没有错误，且 ops/state/last-add.json 不存在或超过 90 分钟，运行一次：
   powershell -NoProfile -ExecutionPolicy Bypass -File ops\pool-maintain.ps1 -Mode Add
   只尝试一次，不要循环。
4. 检查所有槽位的到期时间；如果任一槽位 30 分钟内到期且 Routine 没处理，用 ops/pool-maintain.ps1 或 ops/wsl/rotate_slot.py 轮换。
5. 禁止：git push、向外部平台提交作业、修改使用者工作区或他们的作业文件、停止正在跑的作业（必须先 drain 并等它完成）。
6. 把结论写到 ops/logs/wake-$stamp.md：槽位表、执行的动作、错误、下一步。然后结束。
7. 如果无需动作，回复“无需动作”并附 5 行内摘要。

约束：总时长尽量控制在 20 分钟内；做不完就写清楚下一步，不要无限重试。不要输出 Token/Cookie。
"@

$cliCandidates = @()
if ($env:B4POOL_OPENCODE_CLI) {
    $cliCandidates += $env:B4POOL_OPENCODE_CLI
}
$cliCandidates += @(
    (Join-Path $env:LOCALAPPDATA "Programs\ai.opencode.desktop\resources\opencode-cli.exe"),
    (Get-ChildItem -Path (Join-Path $env:APPDATA "ai.opencode.desktop\cli") `
        -Recurse -Filter "opencode-cli.exe" -ErrorAction SilentlyContinue |
        Sort-Object LastWriteTime -Descending |
        Select-Object -First 1 -ExpandProperty FullName)
)
$cli = $cliCandidates | Where-Object { $_ -and (Test-Path $_) } | Select-Object -First 1
if (-not $cli) {
    throw "opencode-cli.exe not found; set B4POOL_OPENCODE_CLI to its full path"
}

$env:NO_PROXY = "127.0.0.1,localhost"
$env:no_proxy = "127.0.0.1,localhost"
$title = "B4Pool wake " + (Get-Date -Format "MM-dd HH:mm")
Write-Host "[wake] starting agent: $Model"
Write-Host "[wake] log: $wakeLog"

$agentOutput = & $cli run --model $Model --agent pool-ops --format json --auto --title $title $prompt 2>&1
$agentExit = $LASTEXITCODE
$agentOutput | Set-Content -Path $wakeLog -Encoding UTF8

$finalText = ""
foreach ($line in $agentOutput) {
    if (-not $line) { continue }
    try {
        $obj = $line | ConvertFrom-Json
        if ($obj.type -eq "text" -and $obj.part -and $obj.part.text) {
            $finalText += $obj.part.text + "`n"
        }
    } catch {
        # Non-JSON progress lines are kept in wake-*.log.
    }
}
if (-not $finalText.Trim()) {
    $finalText = (($agentOutput | Select-Object -Last 40) | Out-String).Trim()
}

$reportLines = New-Object System.Collections.ArrayList
[void]$reportLines.Add("# B4Pool wake - $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')")
[void]$reportLines.Add("")
[void]$reportLines.Add("- maintenance exit: $maintenanceExit")
[void]$reportLines.Add("- agent exit: $agentExit")
[void]$reportLines.Add("- agent log: ``$wakeLog``")
[void]$reportLines.Add("- agent report: ``$agentReport`` (written by the agent when it follows the prompt)")
[void]$reportLines.Add("- maintenance report: ``$lastMaintenance``")
[void]$reportLines.Add("")
[void]$reportLines.Add("## Maintenance summary")
[void]$reportLines.Add("")
[void]$reportLines.Add('```')
[void]$reportLines.Add($summary)
[void]$reportLines.Add('```')
[void]$reportLines.Add("")
[void]$reportLines.Add("## Agent conclusion")
[void]$reportLines.Add("")
[void]$reportLines.Add($finalText.Trim())
$reportLines | Set-Content -Path $wakeReport -Encoding UTF8

$record = [ordered]@{
    at              = (Get-Date).ToString("o")
    maintenanceExit = $maintenanceExit
    agentExit       = $agentExit
    model           = $Model
    agentLog        = $wakeLog
    agentReport     = $agentReport
    report          = $wakeReport
}
$record | ConvertTo-Json | Set-Content -Path (Join-Path $stateDir "last-wake.json") -Encoding UTF8

Write-Host "[wake] done: maintenance=$maintenanceExit agent=$agentExit"
if ($agentExit -ne 0) { exit $agentExit }
exit $maintenanceExit
