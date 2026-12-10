# 910B4 池自动维护与唤醒

> 目标：不用人工盯着，每 30 分钟检查池；短租槽位提前轮换，长租槽位提前续租，
> 并在条件允许时尝试多加一张卡。
> 使用者接入见 [`../client/README.md`](../client/README.md)。

## 1. 它做什么

Windows 计划任务 `B4Pool-Agent-Wake` 每 30 分钟：

```text
wake-pool-agent.ps1
  ├─ pool-maintain.ps1 -Mode Routine
  │    ├─ 读取 pool.json / slots-status.json / jobs.sqlite
  │    ├─ 短租剩余 <60 分钟 → 轮换
  │    ├─ 长租剩余 <90 分钟 → 轮换
  │    ├─ offline / invalid / expired / drain 卡住 → 尝试恢复
  │    └─ 写 ops/state/last-maintenance.json + ops/logs/maintenance-*.md
  └─ opencode-cli run --agent pool-ops --auto
       ├─ 先读 ops/CONTEXT.md
       ├─ 读维护报告和日志
       ├─ 有错误 → 诊断修复
       ├─ 无错误且加卡冷却结束 → 尝试 Add
       └─ 写 ops/logs/wake-*.md
```

wake 是**新会话**，不继承聊天上下文；`ops/CONTEXT.md` 是持久上下文。

## 2. 文件

```text
ops/
├── README.md                    本文件
├── CONTEXT.md                   给 wake 会话的持久上下文
├── install-wake-task.ps1        安装/重装 30 分钟计划任务
├── wake-pool-agent.ps1          计划任务入口：维护 + 唤醒 agent
├── pool-maintain.ps1            确定性维护（Check / Routine / Add）
├── personal-renew.ps1           B 路 personal 检查/续租（Windows 入口）
├── wsl/
│   ├── pool_common.py           公共路径/命令/板号工具
│   ├── pool_info.py             输出槽位、租约、作业 JSON
│   ├── rotate_slot.py           A 路轮换一个槽位
│   ├── add_card.py              尝试加一张卡（带冷却）
│   ├── add_online_slot.py       B 路 descriptor 注册/开槽
│   ├── probe_slots.py           只读探测每个 Notebook
│   └── job_probe.py             只读查看一个作业的数据库行
├── state/                       运行时状态（不提交）
└── logs/                        运行时日志（不提交）

kit/personal/                    B 路 personal 续租（可选）
├── renew_personal.sh            单槽位：drain → 换租 → probe → smoke → register
├── renew_due.py                 批量检查/续租到期槽位
├── inspect.cjs                  GitCode 网页操作（Playwright）
├── verify_new.py                校验新租约/新板号
├── register_online.py           写回 pool.json
├── make_descriptor.py           手工 detail → descriptor
└── README.md                    依赖、用法、故障处理
```

`pool-maintain.ps1` 只轮换 A 路 `notebookcann` 槽位。B 路 `*-online` 槽位
不在 30 分钟任务里，用 `kit/personal/renew_due.py` 单独检查/续租，或启用
`deploy/systemd/b4pool-personal-renew.timer`。

## 3. 安装

```powershell
# 在 b4pool/ 目录
powershell -NoProfile -ExecutionPolicy Bypass -File .\ops\install-wake-task.ps1 -StartInMinutes 10
```

默认：第一次 10 分钟后，之后每 30 分钟，持续 5 小时，单次最长 25 分钟。
任务只在当前 Windows 用户登录时运行；需要 WSL 和 OpenCode 后台服务可用。

`wake-pool-agent.ps1` 默认模型是 `opencode-go/deepseek-v4.1-flash`。如果你的
OpenCode 没有这个模型，用 `-Model <provider/model>` 指定一个可用模型，或改
脚本里的默认值。`opencode.json` 里的 `pool-ops` agent 负责把编辑限制在
`ops/` 并拒绝危险命令。找不到 `opencode-cli.exe` 时，设置
`B4POOL_OPENCODE_CLI` 为它的完整路径。

管理：

```powershell
Get-ScheduledTaskInfo -TaskName B4Pool-Agent-Wake
Disable-ScheduledTask -TaskName B4Pool-Agent-Wake
Enable-ScheduledTask  -TaskName B4Pool-Agent-Wake
Unregister-ScheduledTask -TaskName B4Pool-Agent-Wake -Confirm:$false
```

## 4. 手动命令

```powershell
# 只读检查
.\ops\pool-maintain.ps1 -Mode Check

# 轮换到期槽位（最多 2 个）
.\ops\pool-maintain.ps1 -Mode Routine

# 尝试加一张卡（90 分钟冷却）
.\ops\pool-maintain.ps1 -Mode Add

# 完整唤醒
.\ops\wake-pool-agent.ps1

# 只维护，不唤醒
.\ops\wake-pool-agent.ps1 -MaintenanceOnly
```

B 路 personal（Windows 入口）：

```powershell
# 只检查，不改池
.\ops\personal-renew.ps1 -DryRun

# 续租到期最近的 2 个
.\ops\personal-renew.ps1 -Apply -Threshold 60 -Max 2

# 单槽位
.\ops\personal-renew.ps1 -DryRun -Slot b4-example-online
```

也可以直接在 WSL/Linux 下运行：

```bash
# 只检查，不改池
python3 kit/personal/renew_due.py --dry-run --threshold 60

# 续租到期最近的 2 个
python3 kit/personal/renew_due.py --apply --threshold 60 --max 2

# 单槽位
B4POOL_DIR="$HOME/.config/b4pool/default" \
  bash kit/personal/renew_personal.sh b4-example-online
```

单个槽位（WSL）：

```bash
cd <REPO>
wsl.exe -d Ubuntu-22.04 -u root -- bash -lc \
  "runuser -u b4pool -- /home/b4pool/.config/b4pool/default/.venv/bin/python \
   /mnt/c/<REPO>/ops/wsl/rotate_slot.py b4-t1 --wait-jobs 600 --attempts 2"
```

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

## 6. 安全边界

- 维护脚本不会 push Git、不会向外部平台提交作业、不会改使用者工作区。
- 轮换前一定 `drain`，并等待该槽位作业结束；不会强停。
- 新 Notebook 必须 probe 到真实板号，且不能和已有槽位重复。
- 加卡返回已有 Notebook 时只记录并跳过，**绝不 stop 已有 Notebook**。
- B 路续租只处理 `-online` / `/online-action/` 槽位；先 drain，再换租。
- B 路证据目录含 provider notebook ID 和页面文本，只留在池主机。
- 日志/状态目录含运行信息，不提交到 Git；Token/Cookie 永远不要写入。

## 7. 故障处理

| 现象 | 处理 |
|---|---|
| `pool_info.py returned no output` | 手动运行 `wsl.exe ... python3 <repo>/ops/wsl/pool_info.py` 看错误 |
| `account token expired` | 刷新或重新导出 Cookie；不要反复重试 |
| `REFRESH_TOKEN_ERROR` | refresh token 服务端失效，重新登录导出 |
| `duplicate board` | 平台又分到同板；等下一轮或手动重建 |
| `register failed` / `open failed` | 看 `ops/logs/maintenance-*.md` 和 WSL 输出 |
| B 路 `Wait for drain` | 槽位还有 active job；等作业结束，不要强停 |
| B 路 Playwright 错误 | 在 `kit/personal` 执行 `npm install`、`npx playwright install chromium` |
| B 路 `Physical board already present` | 平台又分到重复板；脚本不会注册，等下一轮 |
| agent 没运行 | 检查 `opencode-cli.exe` 路径、`opencode service status`、`ops/logs/wake-*.log` |
| 任务没触发 | `Get-ScheduledTaskInfo`；确认用户已登录、任务未禁用 |

## 8. 相关文档

- 建池：`../docs/DEPLOY-FROM-SCRATCH.md`
- 维护：`../docs/MAINTAINER.md`
- B 路续租：`../kit/personal/README.md`
- 入口/网络：`../docs/NETWORK.md`
- 接入：`../docs/USER.md`、`../client/README.md`
- API/SSH：`../docs/POOL-ACCESS.md`
- 安全：`../docs/SECURITY.md`
