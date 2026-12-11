# AGENTS.md — B4Pool 维护者入口

这份文件给后续的 AI agent / 维护者使用。先读这里，再按链接进入细节。
如果你没有聊天上下文，以实时状态为准，不要凭记忆操作。

## 0. 30 秒判断

| 你要做的事 | 先读 | 再执行 |
|---|---|---|
| 看池是否健康 | `ops/state/last-maintenance.json`、`slots-status.json` | `docs/MAINTAINER.md` |
| 看槽位/作业实时状态 | `ops/wsl/pool_info.py` | 只读，不改 |
| 轮换到期槽位 | `ops/wsl/rotate_slot.py` | `docs/OPERATIONS.md` |
| 加一张卡 | `ops/wsl/add_card.py` | 90 分钟冷却，先查重 |
| B 路 personal 续租 | `kit/personal/renew_due.py` | 先 `--dry-run`，需要 Node/Playwright |
| 账号登录/Cookie 失效 | `docs/GITCODE-LOGIN.md` | 人工导出，Agent 导入；不要用密码登录 |
| 配网络入口 | `docs/NETWORK-RUNBOOK.md` | 先确认本机 `healthz` |
| 改 API/UI | `api/`、`ui/` | `tests/` + 本地预览 |
| 排错 | `docs/TROUBLESHOOTING.md` | 保留日志，不删证据 |

## 1. 硬性边界（不可协商）

1. **不读取、不复制、不提交凭证**：`accounts/`、`*.cookies`、`*.oauth`、
   `*.refresh`、`api-tokens.json`、`*.pem`、`*.key`、`pool.env`。
2. **不强停正在跑的作业**：有 active job 时先 `drain`，等待该槽位清空；
   超过等待上限就留下并报告，不要 `stop` 抢时间。
3. **不重复用板**：注册前必须有真实 `physical_device_id`；发现重复只停止
   **新** Notebook，不碰已经在健康槽位上的板。
4. **不修改使用者工作区/作业文件**：池只负责调度和产物，不碰他们的代码。
5. **不向外部平台重复提交**：池维护和平台提交是两件事；没有明确要求不提交。
6. **不 `git push`**：没有明确要求不推送；不 force-push 别人的分支。
7. **单次最多轮换 2 个槽位**：做不完留到下一轮，避免同时断多个槽位。
8. **凭证只留在池主机**：日志、报告、Issue、截图里都不能出现 Token/Cookie。
9. **B 路完整续租要明确授权**：`renew_personal.sh` 会替换 live Notebook；
   没有明确要求时只跑 `renew_due.py --dry-run`。

## 2. 状态从哪里读

按权威顺序：

```text
1. ops/wsl/pool_info.py                 实时槽位、租约、作业（权威）
2. <state_dir>/jobs.sqlite               作业队列（权威）
3. <state_dir>/slots-status.json         coordinator 快照
4. ops/state/last-maintenance.json       最近一次维护结果
5. ops/state/last-add.json               加卡冷却/轮转位置
6. ops/logs/*                            维护日志（只追加，不覆盖）
```

`pool.json` 是槽位表；不要手工改结构，用 `manage_slot.py` / `ops/wsl/*.py`。

## 3. 最短检查命令

在池主机（WSL/Linux）上：

```bash
# 服务
systemctl status b4pool-coordinator b4pool-api --no-pager
journalctl -u b4pool-coordinator -n 80 --no-pager

# 本地健康
curl -fsS http://127.0.0.1:8790/healthz
curl -fsS http://127.0.0.1:8790/v1/public/status | head -40

# 实时槽位/作业
python3 ops/wsl/pool_info.py
```

Windows 维护脚本：

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\ops\pool-maintain.ps1 -Mode Check
```

只读检查不要触发轮换；`-Mode Routine` 才会执行维护动作。

## 4. 轮换一个槽位

```bash
python3 ops/wsl/rotate_slot.py <slot> --wait-jobs 600 --attempts 2
```

脚本会：

1. `drain` 槽位；
2. 等待该槽位 active job 结束；
3. 停止旧 Notebook；
4. 用同账号/TTL/path 创建新 Notebook；
5. 探测真实板号；
6. 板号重复则只停止新 Notebook 并重试；
7. 注册并 `open`。

如果等待超时：**保留现场**，记录 active job 和槽位，下一轮再试。不要手工
`stop` 正在跑的 Notebook。

## 5. 加卡

```bash
python3 ops/wsl/add_card.py
```

规则：

- 90 分钟冷却；不要每轮都加。
- 按 `pool.json` 的账号顺序轮转。
- 平台可能直接返回已有 Notebook（不是新卡）：记录并跳过，**绝不 stop 已有**。
- 新 Notebook 落到重复板：只 stop 新 Notebook。
- 成功后复用无板槽位或新增 `b4-tN`。
- 不要为了凑数量停掉健康槽位。

## 5.1 B 路 personal 续租

先只读检查：

```powershell
.\ops\personal-renew.ps1 -DryRun
```

或 WSL/Linux：

```bash
python3 kit/personal/renew_due.py --dry-run --threshold 60
```

确认到期且用户允许替换 live Notebook 后：

```powershell
.\ops\personal-renew.ps1 -Apply -Threshold 60 -Max 2
```

或：

```bash
python3 kit/personal/renew_due.py --apply --threshold 60 --max 2
```

规则：

- 只处理 `-online` / `/online-action/` 槽位；
- 先 drain，等 active job 结束，不强停；
- 需要 Node + Playwright + Chromium；
- 新租约必须是全新 2h/5h，板号不能重复；
- 失败时保留 `renew-*` 证据目录，不要盲目重跑。

## 5.2 网络入口

只按 [`docs/NETWORK-RUNBOOK.md`](docs/NETWORK-RUNBOOK.md) 操作：

1. 先确认本机 `curl http://127.0.0.1:8790/healthz`。
2. 问清环境，选 Caddy / Cloudflare / Tailscale / 局域网 / SSH。
3. 配完用 `deploy/network/check-entry.sh` 或 `check-entry.ps1` 验收。
4. 不提交真实域名、IP、Token、证书或私钥；只写占位符。
5. 不要把 8790 明文暴露到公网。

## 6. 作业卡住 / Notebook 502

先判断：

```bash
python3 ops/wsl/pool_info.py          # 看 phase、slot、更新时间
curl -fsS http://127.0.0.1:8790/healthz
```

如果 Notebook 502 且 NPU/collect 作业长时间不推进：

1. 确认没有真实进程还在写结果（看 `updated`、日志、作业阶段）；
2. 按 `worker.requeue()` 语义把 `jobs` 行重置为 `queued`：
   `slot/generation/expires` 置空，保留 owner/job/digest/预算；
3. coordinator 会在下一轮重新分配健康槽位；
4. 再轮换原槽位。

不要直接删除 `jobs` 行；不要改 `owner/job/digest`。

## 7. 凭证与 Token

- GitCode 凭证：`<config>/accounts/<account>.{cookies,oauth,refresh}`，权限 600。
- Owner Token：`b4p_...`，由维护者私下分发；服务端只存 SHA-256。
- Token 有过期时间；过期后重新签发，不要复用别人的。
- 如果 refresh 返回 `REFRESH_TOKEN_ERROR`，不要反复重试；重新登录导出完整 Cookie。
- 发现泄露：立即轮换/吊销，清理历史，通知使用者。

更多见 [`docs/SECURITY.md`](docs/SECURITY.md)。

## 8. 修改代码时

```bash
python3 -m unittest discover -s tests -v
python3 ui/dev_server.py --port 8787     # 看板预览
git diff --check
git grep -n -E "b4p_[A-Za-z0-9_-]{20,}|GITCODE_(ACCESS|REFRESH)_TOKEN=|HWWAFSESID=|BEGIN .*PRIVATE KEY" -- '*.py' '*.json' '*.sh' '*.ps1' '*.js' '*.cjs'
```

- 公开状态字段改动：先改 `api/public_status.py` 和 `tests/test_public_status.py`，
  再改 `ui/assets/app.js`。
- 不要在 UI 中直接读 `jobs.sqlite` / `pool.json`；只能消费 `/v1/public/status`。
- 不要新增外部 CDN/字体依赖；看板要能离线打开。
- 不要把本地路径、真实主机名、账号、板号写进文档；用 `<PLACEHOLDER>`。

## 9. 报告格式

维护报告最少包含：

```text
时间：
服务：b4pool-coordinator=active/inactive, b4pool-api=active/inactive
槽位：online/total, invalid/offline 列表
作业：active 数、queued 数、是否有卡住
动作：rotate/add/drain/无
结果：ok/failed + 错误摘要（不含凭证）
下一步：等待/重试/人工
```

没有动作时简短报告即可；不要为了“有输出”而重复轮换。

## 10. 不确定时

- 不确定是否有人在用：先只读检查，不做写操作。
- 不确定是否重复板：不注册，保留新 Notebook 描述，等人工确认。
- 不确定是否该停：不停；让租约自然到期。
- 不确定凭证是否泄露：按泄露处理，先轮换再调查。
