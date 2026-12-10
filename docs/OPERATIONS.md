# 运行手册（自动维护 / 唤醒）

> 完整说明在 [`../ops/README.md`](../ops/README.md)，本文件是维护者速查。
> 命令默认在 `b4pool/` 目录执行。

## 1. 自动任务做什么

Windows 计划任务 `B4Pool-Agent-Wake` 每 30 分钟：

```text
pool-maintain.ps1 -Mode Routine
  → 短租剩余 <60m 轮换
  → 长租剩余 <90m 轮换
  → 先 drain，等作业结束
  → stop → create → probe → 拒绝重复板 → register → open
  → 写 ops/state/last-maintenance.json + ops/logs/maintenance-*.md

opencode-cli run --agent pool-ops --auto
  → 读 ops/CONTEXT.md + 状态 + 日志
  → 有错误就诊断修复
  → 无错误且加卡冷却结束 → 尝试 Add
  → 写 ops/logs/wake-*.md
```

wake 是**新会话**，不继承聊天上下文；`ops/CONTEXT.md` 是持久上下文。

## 2. 安装 / 暂停

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\ops\install-wake-task.ps1 -StartInMinutes 10

Get-ScheduledTaskInfo -TaskName B4Pool-Agent-Wake
Disable-ScheduledTask -TaskName B4Pool-Agent-Wake
Enable-ScheduledTask  -TaskName B4Pool-Agent-Wake
Unregister-ScheduledTask -TaskName B4Pool-Agent-Wake -Confirm:$false
```

## 3. 手动命令

```powershell
.\ops\pool-maintain.ps1 -Mode Check
.\ops\pool-maintain.ps1 -Mode Routine
.\ops\pool-maintain.ps1 -Mode Add
.\ops\wake-pool-agent.ps1
.\ops\wake-pool-agent.ps1 -MaintenanceOnly
```

单槽位：

```bash
cd <REPO>/b4pool
wsl.exe -d Ubuntu-22.04 -u root -- bash -lc \
  "runuser -u b4pool -- /home/b4pool/.config/b4pool/default/.venv/bin/python \
   /mnt/c/<REPO>/ops/wsl/rotate_slot.py b4-t1 --wait-jobs 600 --attempts 2"
```

## 4. 状态与日志

```text
ops/state/last-maintenance.json     最近一次 Routine
ops/state/last-maintenance-Add.json 最近一次加卡
ops/state/last-add.json             加卡冷却
ops/state/last-wake.json            最近一次唤醒
ops/logs/maintenance-*.md           每次维护
ops/logs/wake-*.log                 agent 完整 JSON 输出
ops/logs/wake-*.md                  agent 自己的报告
ops/logs/wake-*-summary.md          wrapper 汇总
```

这些运行文件不提交；`.gitignore` 已排除。

## 5. 阈值与预算

| 项 | 默认 |
|---|---|
| 短租轮换阈值 | 剩余 <60 分钟 |
| 长租轮换阈值 | 剩余 <90 分钟 |
| 单次最多轮换 | 2 个槽位 |
| 单次任务上限 | 25 分钟 |
| 加卡冷却 | 90 分钟 |
| 轮换重试 | 2 次 |
| 等待作业 | 最多 10 分钟 |
| B 路续租阈值 | 剩余 <60 分钟 |
| B 路单次最多 | 2 个槽位 |

## 6. B 路 personal 续租

`pool-maintain.ps1` 只轮换 A 路 `notebookcann` 槽位。B 路 `*-online`
槽位用：

```powershell
# 只检查，不改池
.\ops\personal-renew.ps1 -DryRun

# 续租到期最近的 2 个
.\ops\personal-renew.ps1 -Apply -Threshold 60 -Max 2

# 非 default 配置目录
.\ops\personal-renew.ps1 -DryRun -ConfigDir /home/b4pool/.config/b4pool/lab
```

或单槽位：

```bash
B4POOL_DIR="$HOME/.config/b4pool/default" \
  bash kit/personal/renew_personal.sh b4-example-online
```

可选 systemd timer：

```bash
sudo cp deploy/systemd/b4pool-personal-renew.* /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now b4pool-personal-renew.timer
```

启用前先在池用户下跑一次 `--dry-run`，确认 `pool.json`、Node、Playwright
和 Chromium 都能用。B 路续租会替换 live Notebook，必须先 drain 并等作业结束。

## 7. 恢复原则

1. 先看 `ops/state/last-maintenance.json` 和最新日志。
2. 有 `failed`/`lost` 作业先看 `artifacts/stages/*/run.log`，不要盲目重跑。
3. 槽位 `offline`/`expired` 用 `-Mode Routine`。
4. 连续重复板：等下一轮，不要手工改板号。
5. 不确定的操作：写报告并保持现状，等人工处理。
