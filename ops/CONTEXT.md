# 910B4 池维护上下文

> 这是给自动唤醒会话的**持久上下文**，不是聊天记录。每次 wake 先读本文件，
> 再读 `ops/state/last-maintenance.json`、`ops/state/last-wake.json` 和最新日志。
> 本文件描述通用规则；具体槽位/账号以 `pool.json` 和 `pool_info.py` 为准。

## 1. 目标与边界

- 维护一个共享的 910B4 Notebook 池：长租（例如 10h）+ 短租（例如 2h）。
- 对外提供固定 HTTPS API / SSH 入口，按 Owner 隔离作业。
- 自动任务只做池维护：
  - 轮换到期槽位；
  - 尝试加卡；
  - 记录状态和错误。
- 禁止：
  - `git push`；
  - 向外部平台提交作业（池只负责调度）；
  - 修改使用者工作区或他们的作业文件；
  - 强停正在跑的作业；
  - 手工改 `pool.json` 的结构（用 `ops/wsl/*.py` / `manage_slot.py`）。

## 2. 状态从哪里读

| 来源 | 内容 |
|---|---|
| `ops/state/last-maintenance.json` | 最近一次 Routine 结果（canonical） |
| `ops/state/last-maintenance-Add.json` | 最近一次加卡结果 |
| `ops/state/last-add.json` | 加卡冷却/轮转位置 |
| `ops/state/last-wake.json` | 最近一次唤醒 |
| `ops/logs/maintenance-*.md` | 每次维护的槽位、动作、错误 |
| `ops/wsl/pool_info.py` | 实时槽位、租约、作业 JSON |

如果本文件与实时状态冲突，**以实时状态为准**，并在报告里注明。

## 3. 池的模型

- `pool.json` 的 `slots` 是槽位表；每个槽位有：
  - `env`：Notebook 描述文件（账号、URL、物理板号、TTL）；
  - `account`：GitCode 账号；
  - `drain`：是否停止接新作业。
- `state_dir/jobs.sqlite` 是作业队列；`slots-status.json` 是 coordinator 的状态快照。
- 同一账号可以有多个槽位，但每个槽位都必须有真实 `physical_device_id`，
  否则 `slots_from` 会把它们判为 invalid。
- 不要注册重复物理板；`manage_slot.py` 会拒绝。

## 4. 账号与 Token

- GitCode 凭据在 `~/.config/b4pool/<env>/accounts/`：
  - `<account>.cookies`：`NAME=VALUE` 每行一个；
  - `<account>.oauth`：access token；
  - `<account>.refresh`：refresh token。
- 不要把 Cookie/Token 写进仓库、日志或报告。
- access token 可能只有几天；refresh token 也可能被服务端作废：
  - 刷新失败返回 `REFRESH_TOKEN_ERROR` 时，不要反复重试；
  - 重新登录 GitCode，导出完整 Cookie（含 `HWWAFSESID`/`HWWAFSESTIME`）。
- API 使用 Owner Token（`b4p_...`），与 GitCode 凭据分开。

## 5. 轮换规则

1. 2h 槽位剩余 <60 分钟 → 轮换。
2. 10h 槽位剩余 <90 分钟 → 轮换。
3. 先 `drain`，等该槽位作业结束（最多 10 分钟）。
4. 等 coordinator 状态进入 `draining/expired/offline/invalid`。
5. stop 旧 Notebook → create 同账号/TTL/path → probe 真实板号。
6. 板号重复 → 只 stop 新 Notebook，重试最多 2 次。
7. `manage_slot.py register` → `open`。
8. 单次最多轮换 2 个槽位；做不完留到下一轮。

## 6. 加卡规则

- 加卡有 90 分钟冷却；不要每轮都创建 Notebook。
- `add_card.py` 按 `pool.json` 里的账号顺序轮转尝试。
- 平台可能：
  - 直接返回已有 Notebook（不是新卡）；
  - 新建 Notebook 但落到重复板。
- 返回已有 Notebook 时只记录并跳过，**绝不 stop 已有 Notebook**。
- 新 Notebook 落重复板时只 stop 新 Notebook。
- 成功后复用无板槽位或新增 `b4-tN` 槽位。

## 6.1 B 路 personal 续租

- `*-online` 槽位走 GitCode personal `/online-action/`，不能用 A 路
  `create_env.py` 轮换。
- 先 `python3 kit/personal/renew_due.py --dry-run --threshold 60` 看哪些到期。
- 完整续租会替换 live Notebook，必须确认没有 active job，并且用户允许。
- `renew_personal.sh` 会 drain、等作业、停旧租、网页创建新租、probe 板号、
  拒绝重复板、跑 smoke，再 register/open。
- 需要 Node + Playwright + Chromium；失败时保留 `renew-*` 证据目录。
- 没有明确授权时只做 dry-run，不执行 `renew_personal.sh`。

## 7. 已知限制

- 计划任务只在 Windows 用户登录时运行；WSL/OpenCode 服务需要可用。
- 10h 轮换会短暂中断该槽位；脚本会先 drain。
- 平台可能连续分配重复板；等下一轮，不要手改板号。
- 同一个账号不一定能创建第二台 Notebook；失败是正常情况。

## 8. 给 wake 会话的提醒

- 你没有聊天窗口的上下文；以本文件和 `ops/state`、`ops/logs` 为准。
- Routine `ok=true` 且没有 due/actions/errors 时，简短报告即可，不要重复轮换。
- 有作业在跑时先 drain 并等待；不要为了赶时间强停。
- 不确定的操作：写报告并保持现状，等下一轮或人工处理。
