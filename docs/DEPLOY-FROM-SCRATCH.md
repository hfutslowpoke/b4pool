# 从零建立一个 910B4 共享池

> 目标：在一台 Windows/WSL（或 Linux）主机上，从空目录开始建立
> GitCode Notebook 池、coordinator、HTTPS API、TLS 入口和自动维护。
> TLS 入口可以用 Tailscale、Caddy、Nginx、Cloudflare Tunnel 或局域网自签，
> 不是代码依赖；见 [`NETWORK.md`](NETWORK.md)。
> 本文用占位符；把 `<...>` 换成你的值。
>
> 当前实际部署的完整样例见 [`EXAMPLE-DEPLOYMENT.md`](EXAMPLE-DEPLOYMENT.md)。

## 0. 架构

```text
使用者
  │  HTTPS /pool（Owner Token）
  ▼
TLS 入口（Tailscale / Caddy / Nginx / Cloudflare / 局域网）
  │
  ▼
b4pool_api.py 127.0.0.1:8790
  │  读写 jobs.sqlite / artifacts
  ▼
b4pool.py serve（coordinator）
  │  选择槽位、跑 build/npu/verify
  ▼
GitCode Jupyter Notebook（910B4）
  ▲
  │  create_env.py / probe_notebook.py / b4ctl.py
  └─ GitCode 账号（cookies + oauth + refresh）
```

组件：

| 组件 | 文件 | 作用 |
|---|---|---|
| Notebook 管理 | `kit/create_env.py`、`stop_env.py` | 创建/停止 GitCode Notebook |
| 板号探测 | `kit/probe_notebook.py` | 读真实 910B4 板号，拒绝重复板 |
| Coordinator | `kit/pool/b4pool.py`、`worker.py` | 作业队列、槽位调度、产物收集 |
| 槽位管理 | `kit/pool/manage_slot.py` | drain/register/open |
| HTTPS API | `api/b4pool_api.py` | Owner Token、提交/查询/下载 |
| B 路续租 | `kit/personal/` | personal `/online-action/` 槽位续租 |
| 自动维护 | `ops/` | 30 分钟轮换/续租/加卡/诊断 |
| 入口 | 任选 TLS 入口 | HTTPS 443 + 可选 SSH |

## 1. 前置条件

- Windows 10/11 + WSL2 Ubuntu 22.04，或一台 Linux 主机。
- Python 3.10+、`python3-venv`、`git`、`curl`、`openssl`。
- 一个 TLS 入口：Tailscale 账号、Cloudflare 域名、Caddy/Nginx + 域名，或
  局域网自签证书。只跑 SSH 入口时不需要 HTTPS。
- 一个或多个 GitCode 账号，能访问：
  - `https://web-api.gitcode.com`
  - `https://aihub-run.gitcode.com`
- 每个账号至少有一个可用的 access token；推荐同时有 refresh token 和
  `HWWAFSESID`/`HWWAFSESTIME` Cookie。

## 2. 创建池用户和目录

```bash
sudo adduser --disabled-password --gecos "" b4pool
sudo -iu b4pool
```

目录约定：

```text
/home/b4pool/.local/share/910b4-pool/
├── kit/        # 本仓库 kit/
├── api/        # 本仓库 api/
├── ui/         # 本仓库 ui/
└── deploy/     # 本仓库 deploy/

/home/b4pool/.config/b4pool/default/
├── accounts/   # <account>.cookies/.oauth/.refresh
├── notebooks/  # Notebook 描述 JSON
├── state/      # jobs.sqlite / slots-status.json
├── pool.json
├── api-tokens.json
└── api-audit.log
```

权限：

```bash
chmod 700 ~/.config/b4pool ~/.config/b4pool/default
chmod 700 ~/.config/b4pool/default/{accounts,notebooks,state}
```

## 3. 安装 kit

从仓库拷贝（或在池主机上 clone 仓库）：

```bash
<REPO>/b4pool
sudo -u b4pool mkdir -p ~/.local/share/910b4-pool
sudo cp -a kit/. ~/.local/share/910b4-pool/kit/
sudo cp -a api/. ~/.local/share/910b4-pool/api/
sudo cp -a ui/. ~/.local/share/910b4-pool/ui/
sudo cp -a deploy/. ~/.local/share/910b4-pool/deploy/
sudo chown -R b4pool:b4pool ~/.local/share/910b4-pool
```

创建 venv：

```bash
sudo -u b4pool python3 -m venv ~/.config/b4pool/default/.venv
sudo -u b4pool ~/.config/b4pool/default/.venv/bin/pip install -r ~/.local/share/910b4-pool/kit/requirements.txt
```

也可以用 `kit/pool/setup-coordinator.sh`，它会创建 venv 并生成
`pool.json`：

```bash
cd ~/.local/share/910b4-pool/kit
B4POOL_DIR=~/.config/b4pool/default bash pool/setup-coordinator.sh
```

## 4. 导入 GitCode 账号

每个账号三个文件：

```text
~/.config/b4pool/default/accounts/<account>.cookies
~/.config/b4pool/default/accounts/<account>.oauth
~/.config/b4pool/default/accounts/<account>.refresh
```

`cookies` 格式：每行 `NAME=VALUE`，不是 Netscape TSV。至少包含：

```text
GITCODE_ACCESS_TOKEN=...
GITCODE_REFRESH_TOKEN=...
HWWAFSESID=...
HWWAFSESTIME=...
```

从 Cookie 文件派生 token：

```bash
ACC=~/.config/b4pool/default/accounts
python3 - "$ACC" <<'PY'
import sys
from pathlib import Path
acc = Path(sys.argv[1])
cookies = (acc / "account.cookies").read_text()
pairs = dict(
    line.strip().split("=", 1)
    for line in cookies.splitlines()
    if "=" in line and not line.lstrip().startswith("#")
)
(acc / "account.oauth").write_text(pairs["GITCODE_ACCESS_TOKEN"].strip() + "\n")
(acc / "account.refresh").write_text(pairs["GITCODE_REFRESH_TOKEN"].strip() + "\n")
PY
chmod 600 "$ACC"/*
```

> 把 `account` 换成真实账号名。不要提交这些文件。

验证 refresh：

```bash
~/.config/b4pool/default/.venv/bin/python \
  ~/.local/share/910b4-pool/kit/refresh_tokens.py --account <account>
```

如果返回 `REFRESH_TOKEN_ERROR`：refresh token 已服务端失效，重新登录 GitCode
导出完整 Cookie；不要反复重试。

## 5. 创建第一台 Notebook

```bash
KIT=~/.local/share/910b4-pool/kit
PY=~/.config/b4pool/default/.venv/bin/python
CFG=~/.config/b4pool/default

$PY $KIT/create_env.py \
  --account <account> \
  --ttl 600 \
  --path <NOTEBOOK_PATH> \
  --scan-file <SCAN_FILE> \
  --out $CFG/notebooks/slot-a.json
```

`create_env.py` 会等待 Notebook ready，并写：

```json
{
  "account": "...",
  "notebook_id": "...",
  "base_url": "https://aihub-run.gitcode.com/...",
  "path": "...",
  "scan_file": "...",
  "ttl_minutes": 600,
  "created_at": "2026-...+0800"
}
```

探测真实板号：

```bash
$PY $KIT/probe_notebook.py \
  $CFG/notebooks/slot-a.json \
  $CFG/notebooks/slot-a.checked.json
```

`checked.json` 必须有 `"physical_device_id": "..."`。没有就说明 Jupyter/CANN
不通，不要注册。

2h 短租把 `--ttl 600` 换成 `--ttl 120`。

停止：

```bash
$PY $KIT/stop_env.py --account <account> --env-file $CFG/notebooks/slot-a.json
```

## 6. 配置 coordinator

复制并编辑：

```bash
cp $KIT/pool/pool.example.json $CFG/pool.json
```

最小结构：

```json
{
  "state_dir": "/home/b4pool/.config/b4pool/default/state",
  "account_dir": "/home/b4pool/.config/b4pool/default/accounts",
  "slots": {
    "slot-a": {
      "env": "/home/b4pool/.config/b4pool/default/notebooks/slot-a.json",
      "account": "<account>",
      "drain": true
    }
  }
}
```

启动 coordinator（前台调试）：

```bash
$PY $KIT/pool/b4pool.py --config $CFG/pool.json serve
```

注册并打开槽位：

```bash
$PY $KIT/pool/manage_slot.py --config $CFG/pool.json \
  register slot-a $CFG/notebooks/slot-a.checked.json
$PY $KIT/pool/manage_slot.py --config $CFG/pool.json open slot-a
```

状态：

```bash
$PY $KIT/pool/b4pool.py --config $CFG/pool.json --local env1 status
```

`register` 要求：

- 槽位 `drain=true`；
- 没有活跃作业；
- 描述文件有真实 `physical_device_id`；
- 租约剩余 >15 分钟；
- 板号不和其他槽位重复。

## 7. 启动 HTTPS API

```bash
$PY ~/.local/share/910b4-pool/api/b4pool_api.py serve \
  --config $CFG/pool.json --bind 127.0.0.1 --port 8790
```

发 Owner Token：

```bash
$PY ~/.local/share/910b4-pool/api/b4pool_api.py token issue \
  --owner alice --ttl 604800 --label alice
```

输出只显示一次明文 Token；把 `b4p_...` 私下发给使用者。

验证：

```bash
curl -fsS http://127.0.0.1:8790/healthz
curl -fsS -H "Authorization: Bearer <token>" http://127.0.0.1:8790/v1/whoami
```

看板与公开状态：

```text
http://127.0.0.1:8790/                 零依赖看板
http://127.0.0.1:8790/v1/public/status 公开聚合状态（无需 Token）
```

看板只显示槽位、队列和 ETA 聚合信息；owner、真实 job ID、notebook_id、
板号和凭证不会出现。公开状态默认 120 请求/分钟/IP，可用
`B4POOL_PUBLIC_RATE_LIMIT` 调整。

## 8. TLS 入口（任选一种）

API 只监听 `127.0.0.1:8790`，不需要知道外面是哪种入口。方案对照见
[`NETWORK.md`](NETWORK.md)，逐方案安装/DNS/防火墙/验收命令见
[`NETWORK-RUNBOOK.md`](NETWORK-RUNBOOK.md)。

### 8.1 Tailscale

```bash
curl -fsSL https://tailscale.com/install.sh | sh
sudo tailscale up
tailscale status
```

```bash
# 公网 HTTPS（使用者不需要装 Tailscale）
sudo tailscale funnel --bg 443 http://127.0.0.1:8790
# 或挂在 /pool
sudo tailscale funnel --bg --set-path /pool 443 http://127.0.0.1:8790

# 只在 tailnet 内
sudo tailscale serve --bg 443 http://127.0.0.1:8790

# SSH 入口：TLS 终止 TCP 8443 → 本机 2222
sudo tailscale serve --bg --tcp 8443 tcp://127.0.0.1:2222
```

客户端配置见 [`TAILSCALE-CLIENT.md`](TAILSCALE-CLIENT.md)。

### 8.2 Caddy（自动 HTTPS）

```bash
sudo cp deploy/Caddyfile.example /etc/caddy/Caddyfile
sudo caddy run --config /etc/caddy/Caddyfile
```

把 `pool.example.com` 换成你的域名。局域网可以用 `tls internal`，见
[`../deploy/Caddyfile.example`](../deploy/Caddyfile.example)。

### 8.3 Nginx + Let's Encrypt

```bash
sudo cp deploy/nginx-pool.conf.example /etc/nginx/conf.d/b4pool.conf
sudo nginx -t && sudo systemctl reload nginx
```

### 8.4 Cloudflare Tunnel

```bash
cloudflared tunnel login
cloudflared tunnel create b4pool
cloudflared tunnel route dns b4pool pool.example.com
cloudflared tunnel run --url http://127.0.0.1:8790 b4pool
```

### 8.5 局域网 / 直接 TLS

- Caddy `tls internal`，把根证书分发给使用者；
- 或给 API 加 `--tls-cert/--tls-key` 直接 HTTPS；
- 客户端用 `--ca-file` 信任证书，临时测试才用 `--insecure`。

> 不要把 8790 明文暴露到公网。公网入口必须有 TLS、防火墙和 Owner Token。

## 9. systemd

```bash
sudo cp deploy/systemd/*.service /etc/systemd/system/
sudo cp deploy/systemd/*.timer /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now b4pool-coordinator.service
sudo systemctl enable --now b4pool-api.service
sudo systemctl enable --now b4pool-refresh.timer
```

这些 unit 默认 `User=b4pool`、`/home/b4pool`。换用户/路径时修改 unit。
检查：

```bash
systemctl status b4pool-coordinator b4pool-api --no-pager
journalctl -u b4pool-coordinator -n 50 --no-pager
systemctl list-timers b4pool-refresh.timer --no-pager
```

## 10. Windows 自动维护

在 Windows 仓库的 `b4pool/` 目录：

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\ops\pool-maintain.ps1 -Mode Check
powershell -NoProfile -ExecutionPolicy Bypass -File .\ops\install-wake-task.ps1 -StartInMinutes 10
```

默认每 30 分钟：

- 短租剩余 <60 分钟 → 轮换；
- 长租剩余 <90 分钟 → 轮换；
- 每次最多 2 个槽位；
- 加卡 90 分钟冷却。

详见 [`OPERATIONS.md`](OPERATIONS.md) 和 [`../ops/README.md`](../ops/README.md)。

## 11. 验证

```bash
# 池状态
$PY $KIT/pool/b4pool.py --config $CFG/pool.json --local env1 status

# API
curl -fsS http://127.0.0.1:8790/healthz

# 冒烟
cd ~/.local/share/910b4-pool/kit/smoke
bash build.sh
bash run_npu.sh
bash verify.sh
```

成功标准：

- `pool status` 至少一个 `online` 槽位；
- `/healthz` 200；
- `whoami` 返回 owner；
- 一个最小 job 从 `queued → upload → build → npu → verify → done`；
- `verified.txt` 是 PASS。

## 12. 扩容 / 加卡

新增账号：

1. 导入 `.cookies/.oauth/.refresh`；
2. `create_env.py --ttl 600` 或 `--ttl 120`；
3. `probe_notebook.py`；
4. 在 `pool.json` 加槽位；
5. `manage_slot.py register/open`。

加卡（不改现有槽位）：

```powershell
.\ops\pool-maintain.ps1 -Mode Add
```

或手工用 `ops/wsl/add_card.py`。它会：

- 尝试配置里的账号；
- 返回已有 Notebook 时只记录，不停；
- 新 Notebook 落重复板时只停新 Notebook；
- 成功则复用无板槽位或新增 `b4-tN`。

## 13. 安全与备份

- 不把 `accounts/`、`api-tokens.json`、`api-audit.log` 提交到 Git。
- 备份（离线、加密）：
  - `pool.json`；
  - `notebooks/*.json`（含板号/URL）；
  - `accounts/*`（敏感）；
  - `state/jobs.sqlite`（可选）。
- Token 轮换：
  - GitCode：重新登录导出 Cookie；
  - Owner Token：`token revoke <id>` 后重新 `issue`；
  - SSH：移除 `authorized_keys` 旧公钥。
- 不要把私钥、Cookie、Token 写进日志或报告。

## 14. 从零清单

```text
[ ] WSL/Linux、Python 3.10+、venv、git
[ ] 池用户和目录权限 700
[ ] kit/api/deploy 安装
[ ] 账号 .cookies/.oauth/.refresh，refresh 验证
[ ] 第一台 Notebook create + probe
[ ] pool.json + coordinator serve
[ ] manage_slot register/open
[ ] api serve + token issue + whoami
[ ] TLS 入口（Tailscale/Caddy/Nginx/Cloudflare/LAN）或只用 SSH
[ ] systemd coordinator/api/refresh
[ ] Windows ops/wake
[ ] 可选：B 路 kit/personal 续租 dry-run
[ ] smoke job PASS
[ ] 安全扫描：无 Cookie/Token/私钥进入仓库
```

完成后，维护者可以按 [`MAINTAINER.md`](MAINTAINER.md) 日常运维，使用者按
[`USER.md`](USER.md) 接入。
