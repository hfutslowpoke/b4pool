# 910B4 池接入（HTTPS API / SSH）

## 1. 两种入口

| 入口 | 地址 | 适用 |
|---|---|---|
| HTTPS API（推荐） | `https://<POOL_HOST>/pool` | 只允许 HTTP/HTTPS 的环境；不需要 SSH |
| SSH（TLS 终止 TCP） | `<POOL_HOST>:8443` | 有完整出站 SSH 的网络；forced command，无 shell |
| 本机 SSH | `127.0.0.1:2222` | 只在池主机本机使用 |

`<POOL_HOST>` 可以是 Tailscale DNS 名、Caddy/Nginx 域名、Cloudflare
Tunnel 域名或局域网主机名。入口方案见 [`NETWORK.md`](NETWORK.md)，完整配置
步骤见 [`NETWORK-RUNBOOK.md`](NETWORK-RUNBOOK.md)；Tailscale 只是其中一种，
不是必须。

每个使用者一个 Owner Token，默认走 HTTPS API。

## 2. HTTPS API

### 2.1 Token

维护者单独发给你。本地放在：

```text
client/token.txt
client/env.sh
client/env.ps1
```

环境变量：

```bash
export B4POOL_API_URL="https://<POOL_HOST>/pool"
export B4POOL_TOKEN="b4p_..."
export B4POOL_OWNER="<owner>"
```

请求头：

```http
Authorization: Bearer b4p_...
```

### 2.2 接口

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/v1/status` | 池状态 + 自己未完成的作业 |
| GET | `/v1/jobs?limit=50` | 自己的作业列表 |
| GET | `/v1/jobs/{job}` | 作业状态 |
| POST | `/v1/jobs/{job}?build_s=600&npu_s=900` | 提交，body 为 tar.gz |
| GET | `/v1/jobs/{job}/artifacts` | 下载 `artifacts.tar.gz` |
| GET | `/v1/jobs/{job}/artifacts/list` | 列出产物 |
| GET | `/v1/whoami` | Token 信息 |
| GET | `/healthz` | 健康检查 |

### 2.3 客户端

```bash
python3 client/b4pool_http.py whoami
python3 client/b4pool_http.py status
python3 client/b4pool_http.py jobs --limit 20
python3 client/b4pool_http.py submit <job> ./staging --build-sec 600 --npu-sec 900
python3 client/b4pool_http.py job <job>
python3 client/b4pool_http.py artifacts <job>
python3 client/b4pool_http.py fetch <job> artifacts/<job>.tar.gz
```

### 2.4 staging 约定

`staging/` 必须包含 `run_npu.sh`；`build.sh`、`verify.sh` 可选。池会：

```text
upload → build.sh（如有）→ run_npu.sh → verify.sh（如有）→ 收集 artifacts
```

最小模板在 `client/staging-example/`。

### 2.5 限制

- 压缩 ≤64 MiB，解压 ≤256 MiB。
- 作业 ID：`[a-z0-9][a-z0-9-]{0,63}`。
- `build_s`、`npu_s` ≤3600。
- 每 Token 有请求速率限制。
- 所有提交/下载写入 API 审计日志。

## 3. SSH（可选）

```sshconfig
Host b4-pool
    HostName <POOL_HOST>
    Port 8443
    User b4pool
    IdentityFile ~/.ssh/b4-pool-<owner>
    IdentitiesOnly yes
    StrictHostKeyChecking accept-new
    ProxyCommand openssl s_client -quiet -connect %h:%p -servername %h
```

主机指纹由维护者提供；首次连接核对：

```text
SHA256:<POOL_HOST_FINGERPRINT>
```

本机直连（池主机上）：

```bash
ssh -p 2222 -i ~/.ssh/b4-pool-<owner> b4pool@127.0.0.1
echo '{"action":"status"}' | ssh -T -p 2222 -i ~/.ssh/b4-pool-<owner> b4pool@127.0.0.1
```

SSH 客户端脚本在仓库 `kit/pool/b4pool.py`，只用 Python 标准库，
不需要额外安装依赖：

```bash
python3 kit/pool/b4pool.py --ssh b4-pool status
python3 kit/pool/b4pool.py --ssh b4-pool job <job>
python3 kit/pool/b4pool.py --ssh b4-pool fetch <job> artifacts/<job>.tar.gz
```

## 4. 队列与槽位

- 池按 owner 和压力排队；同一 owner 建议一次只压一个作业。
- 槽位由维护者创建/轮换；使用者不需要管租约。
- 作业阶段：`queued → upload → build → npu → verify → collect → done`。
- `failed` / `lost` 表示失败；先看 `artifacts/stages/*/run.log`。
- 槽位过期后是 `expired`，由维护者重建 Notebook。

## 5. 产物

`fetch` 下载的 `artifacts.tar.gz` 里通常有：

```text
artifacts/stages/build/run.log
artifacts/stages/npu/run.log
artifacts/stages/verify/run.log
artifacts/verified.txt
artifacts/*.bin / *.txt
```

先看 `verified.txt` 和三个 `run.log`，再决定改代码还是重跑。
