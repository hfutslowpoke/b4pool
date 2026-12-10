# Architecture

B4Pool 由四个可独立替换的部分组成：**槽位**、**协调器**、**API**、**看板**。
它们共享两个状态文件：`pool.json`（槽位表）和 `jobs.sqlite`（队列）。

## 1. 数据流

```text
GitCode 账号
  │ create_env.py / probe_notebook.py / stop_env.py
  ▼
Notebook 描述 JSON（account, notebook_id, base_url, created_at,
                    ttl_minutes, physical_device_id）
  │
  ▼
pool.json ── slots ──► b4pool.py serve（coordinator）
                          │  worker.py: 选槽、阶段推进、产物收集
                          ▼
                     jobs.sqlite
                          │
              ┌───────────┴───────────┐
              ▼                       ▼
      b4pool_api.py            slots-status.json
      Owner API / 公开状态            │
              │                       │
              └───────────┬───────────┘
                          ▼
                     ui/index.html
```

## 2. 槽位

每个槽位是 `pool.json.slots` 的一项：

```json
{
  "env": "~/.config/b4pool/default/notebooks/t1.json",
  "account": "account-a",
  "drain": false
}
```

描述文件必须包含真实 `physical_device_id`；否则协调器把它标为 `invalid`。
同一块物理板不能出现在两个槽位；`manage_slot.py register` 会拒绝重复。

槽位状态由 `worker.write_status()` 写入 `slots-status.json`：

```text
online      健康、可接新作业
draining    手动 drain 或租约进入 15 分钟保护窗口
checking    正在探测
offline     探测失败
expired     租约已过期
invalid     描述文件/板号/账号冲突
unconfigured 配置了但没有描述文件
```

## 3. 作业

`jobs.sqlite` 一行一个 `(owner, job)`：

```text
queued → upload → build → ready → npu → verify → collect → done
                                                   └→ failed / lost
```

- `build` 仅在 staging 有 `build.sh` 时出现。
- `verify` 仅在 staging 有 `verify.sh` 时出现。
- `npu_started` / `npu_elapsed` 由 worker 记录。
- 作业按 owner 隔离；API 只返回该 Token 的作业。

调度器 `worker.choose_slot()` 会考虑：

- 槽位是否 draining；
- 上游（upload/build/ready）作业窗口 `BUILD_WINDOW=2`；
- NPU backlog；
- 租约剩余 + `GUARD=15min`；
- legacy SDK 路径限制（`/online-action/` 不走旧 SDK）。

## 4. API

`api/b4pool_api.py` 是纯标准库 HTTP 服务：

- Owner API：`/v1/status`、`/v1/jobs/*`、`/v1/whoami`；
- 公开 API：`/v1/public/status`；
- 静态看板：`/`、`/ui/*`；
- 健康检查：`/healthz`。

Owner Token 只存 SHA-256；请求按 token 限速。公开状态按 IP 限速，且只输出
聚合数据。API 默认监听 `127.0.0.1:8790`，TLS 由任选入口终止：Tailscale、
Cloudflare Tunnel、Caddy、Nginx、局域网证书，或 API 自己的
`--tls-cert/--tls-key`。见 [`NETWORK.md`](NETWORK.md)。

## 5. 看板

`ui/` 是零依赖静态页面：

- `app.js` 每 5 秒请求 `v1/public/status`；
- 连接失败时显示内置演示数据，并明确标注“演示模式”；
- 只在 `localStorage` 保存主题偏好，不使用 Cookie；
- 所有动态文本转义，状态 class 使用白名单。

看板与 API 的契约在 [`ui/README.md`](../ui/README.md) 和
[`docs/HTTPS-API.md`](HTTPS-API.md) 中维护。

## 6. 维护

`ops/` 是 Windows 侧自动维护：

- `wake-pool-agent.ps1`：每 30 分钟唤醒；
- `pool-maintain.ps1`：确定性检查/轮换/续租；
- `wsl/rotate_slot.py`：A 路单槽位轮换；
- `wsl/add_card.py`：加卡（90 分钟冷却）；
- `wsl/add_online_slot.py`：B 路 descriptor 注册；
- `wsl/probe_slots.py`、`wsl/job_probe.py`：只读诊断；
- `kit/personal/renew_due.py`：B 路 personal 槽位批量续租。

维护规则和硬性边界见 [`AGENTS.md`](../AGENTS.md)。

## 7. 扩展点

- **新状态字段**：先改 `api/public_status.py` 和测试，再改 UI。
- **新槽位类型**：在描述文件里加字段，在 `worker.slots_from()` 校验。
- **新入口**：API 不直接暴露公网；通过任意 TLS 反代或 API 直接 TLS。
- **历史趋势**：建议在 API 侧增加只读时间序列，不要从 UI 直连数据库。
