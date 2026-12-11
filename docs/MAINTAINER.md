# 维护者指南

> Agent 维护者先读 [`AGENTS.md`](../AGENTS.md)；本文是人工维护的完整参考。
>
> 你负责池本身：Notebook 槽位、coordinator、HTTPS API、TLS 入口、
> 账号 Token 和自动维护。使用者只拿 Owner Token 提交作业。
>
> 从零建池见 [`DEPLOY-FROM-SCRATCH.md`](DEPLOY-FROM-SCRATCH.md)；
> 脱敏部署样例见 [`EXAMPLE-DEPLOYMENT.md`](EXAMPLE-DEPLOYMENT.md)。

## 1. 池的组成

| 组件 | 位置 | 作用 |
|---|---|---|
| kit | `~/.local/share/910b4-pool/kit` | 创建/停止/探板/刷新/Jupyter |
| coordinator | `kit/pool/b4pool.py serve` | 作业队列、槽位调度、产物 |
| API | `~/.local/share/910b4-pool/api/b4pool_api.py` | Owner Token、提交/查询/下载 |
| 账号 | `~/.config/b4pool/default/accounts/` | GitCode Cookie/OAuth |
| 配置 | `~/.config/b4pool/default/pool.json` | 槽位表 |
| 状态 | `~/.config/b4pool/default/state/` | `jobs.sqlite`、`slots-status.json` |
| 入口 | 任选 | HTTPS 443、可选 SSH |
| 自动维护 | `ops/` | 30 分钟轮换/续租/加卡/诊断 |
| B 路续租 | `kit/personal/` | personal `/online-action/` 槽位 |

账号登录、Cookie 导出和 Agent 导入流程见
[`GITCODE-LOGIN.md`](GITCODE-LOGIN.md)。不要用账号密码做自动化登录。

## 2. 日常检查

```bash
# 槽位/作业/到期
python3 ~/.local/share/910b4-pool/kit/pool/b4pool.py \
  --config ~/.config/b4pool/default/pool.json --local env1 status

# systemd
systemctl status b4pool-coordinator b4pool-api --no-pager
systemctl list-timers b4pool-refresh.timer --no-pager

# 最近日志
journalctl -u b4pool-coordinator -n 80 --no-pager
```

Windows 侧：

```powershell
.\ops\pool-maintain.ps1 -Mode Check
Get-ScheduledTaskInfo -TaskName B4Pool-Agent-Wake
```

## 3. 槽位生命周期

```text
create_env.py（10h/2h）
  → probe_notebook.py（真实板号）
  → pool.json 增加槽位（drain=true）
  → manage_slot.py register
  → manage_slot.py open
  → 作业运行
  → 到期/故障：drain → stop → 重建 → register/open
```

关键约束：

- 一个槽位必须有真实 `physical_device_id`；
- 不能注册重复板；
- `register` 要求 `drain=true`、无活跃作业、租约 >15 分钟；
- 同一账号可以有多个槽位，但所有槽位都必须有板号。

## 4. 轮换

自动：

```powershell
.\ops\pool-maintain.ps1 -Mode Routine
```

规则：

- 短租（≤3h）剩余 <60 分钟；
- 长租（>3h）剩余 <90 分钟；
- 每次最多 2 个；
- 先 drain，等作业结束（最多 10 分钟）；
- stop → create → probe → 拒绝重复板 → register/open。

手动单槽位：

```bash
python3 ~/.local/share/910b4-pool/kit/pool/b4pool.py \
  --config ~/.config/b4pool/default/pool.json --local env1 status

python3 <REPO>/ops/wsl/rotate_slot.py b4-t1 \
  --wait-jobs 600 --attempts 2
```

（`rotate_slot.py` 以池用户运行，使用 `pool.json` 的账号/TTL/path。）

## 5. 加卡

```powershell
.\ops\pool-maintain.ps1 -Mode Add
```

行为：

- 按 `pool.json` 的账号顺序轮转；
- 同一账号返回已有 Notebook → 只记录，不停；
- 新 Notebook 落重复板 → 只停新 Notebook；
- 成功 → 复用无板槽位或新增 `b4-tN`；
- 90 分钟冷却，避免每轮都建 Notebook。

平台限制：

- 同账号不一定能创建第二台；
- 可能连续分配重复板；
- 这不是故障，等下一轮或换账号。

## 5.1 B 路 personal 槽位

`*-online` 槽位走 GitCode personal `/online-action/`，不能用 A 路的
`create_env.py` 轮换。Windows 入口：

```powershell
.\ops\personal-renew.ps1 -DryRun
.\ops\personal-renew.ps1 -Apply -Threshold 60 -Max 2
```

单槽位（WSL/Linux）：

```bash
cd <REPO>
B4POOL_DIR="$HOME/.config/b4pool/default" \
  bash kit/personal/renew_personal.sh b4-example-online
```

批量检查/续租：

```bash
python3 kit/personal/renew_due.py --dry-run --threshold 60
python3 kit/personal/renew_due.py --apply --threshold 60 --max 2
```

规则：

- 只处理 `-online` 或 `/online-action/` descriptor；
- 先 drain 并等作业结束，不强停；
- 通过 GitCode 网页创建/停止，需要 Node + Playwright；
- 新租约必须是全新 2h/5h，板号不能与其它 active 槽位重复；
- 跑完 upload/build/npu/verify smoke 才 register/open。

详细说明和故障处理见 [`../kit/personal/README.md`](../kit/personal/README.md)。

## 6. 账号与 Token

- GitCode 凭据：`accounts/<account>.cookies/.oauth/.refresh`。
- Owner Token：`api-tokens.json`，只存 SHA-256；明文只显示一次。
- access token 可能只有几天；refresh token 也可能被服务端作废。
- `REFRESH_TOKEN_ERROR` → 重新登录导出完整 Cookie，不要反复刷新。
- 详细格式见 [`SECURITY.md`](SECURITY.md)。

## 7. API

```bash
python3 ~/.local/share/910b4-pool/api/b4pool_api.py serve \
  --config ~/.config/b4pool/default/pool.json --bind 127.0.0.1 --port 8790
```

发 Token：

```bash
python3 ~/.local/share/910b4-pool/api/b4pool_api.py token issue \
  --owner <owner> --ttl 604800 --label <label>
```

默认只监听 `127.0.0.1`；TLS 由任选入口终止（Tailscale、Caddy、Nginx、
Cloudflare Tunnel、局域网证书），也可以给 API 加 `--tls-cert/--tls-key`。
详见 [`NETWORK.md`](NETWORK.md)、[`POOL-ACCESS.md`](POOL-ACCESS.md) 和
[`HTTPS-API.md`](HTTPS-API.md)。

## 8. 自动维护

```powershell
.\ops\install-wake-task.ps1 -StartInMinutes 10
```

每 30 分钟：

1. `pool-maintain.ps1 -Mode Routine`
2. `opencode-cli run --agent pool-ops --auto`

wake 是新会话，读 `ops/CONTEXT.md` + 状态 + 日志；没有聊天上下文。

日志/状态：

```text
ops/state/last-maintenance.json
ops/state/last-add.json
ops/state/last-wake.json
ops/logs/maintenance-*.md
ops/logs/wake-*.md
```

## 9. 故障处理

| 现象 | 处理 |
|---|---|
| `expired` / `offline` | `-Mode Routine` 会强制恢复 |
| 重复板 | 等下一轮；不要手改板号 |
| `REFRESH_TOKEN_ERROR` | 重新登录导出 Cookie |
| `register failed` | 检查 drain、活跃作业、租约、板号重复 |
| B 路 `Wait for drain` | 该 personal 槽位还有 active job；等结束，不要强停 |
| B 路 Playwright 错误 | 在 `kit/personal` 执行 `npm install` 和 `npx playwright install chromium` |
| API 401 | Token 过期/拼错；`token issue` 新 Token |
| 作业 `lost` | Notebook 到期/换板；换新 job id 重跑 |
| Python/WS 错误 | 看 `journalctl`、`kit/check_ws.py`、`probe_notebook.py` |

更多见 [`TROUBLESHOOTING.md`](TROUBLESHOOTING.md)。

## 10. 安全与备份

- 不提交 `accounts/`、`api-tokens.json`、`api-audit.log`。
- 备份 `pool.json`、`notebooks/*.json`、`accounts/*`（加密离线）。
- 泄露时：轮换 Token、重新导出 Cookie、移除旧 SSH 公钥、清理 Git 历史。
- 不要把 Cookie/Token 写进日志、报告、README。
