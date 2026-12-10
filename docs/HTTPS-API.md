# 910B4 池 HTTPS 作业接口

给无法使用 SSH 的环境（例如出站只允许 HTTP/HTTPS、TLS Inspection 代理会
拦截 8443 上的非 HTTP 流量）使用。调度、队列、Owner 隔离和产物归档与 SSH
入口完全共用。

## 地址

```text
API:    https://<POOL_HOST>/pool
看板:   https://<POOL_HOST>/pool/
健康:   https://<POOL_HOST>/pool/healthz
公开状态: https://<POOL_HOST>/pool/v1/public/status
```

- 只走 443，标准 HTTPS。
- 不需要 SSH，也不需要 Tailscale 客户端；任何能访问 HTTPS 入口的环境都可以。
- 入口怎么建：见 [`NETWORK-RUNBOOK.md`](NETWORK-RUNBOOK.md)。
- 认证使用 **Owner 限定的短期 Token**。

## Token

向维护者索取，形如 `b4p_...`。Token 绑定一个 owner，只能看到和操作该
owner 自己的作业。默认有效期 7 天，可随时吊销。

请求头：

```http
Authorization: Bearer b4p_...
```

## 客户端（推荐）

`client/b4pool_http.py` 是纯标准库客户端。

```bash
export B4POOL_API_URL=https://<POOL_HOST>/pool
export B4POOL_TOKEN=b4p_...

python3 client/b4pool_http.py whoami
python3 client/b4pool_http.py status
python3 client/b4pool_http.py jobs --limit 20
python3 client/b4pool_http.py submit my-job-01 ./staging --build-sec 180 --npu-sec 300
python3 client/b4pool_http.py job my-job-01
python3 client/b4pool_http.py artifacts my-job-01
python3 client/b4pool_http.py fetch my-job-01 artifacts.tar.gz
```

- `staging/` 必须包含 `run_npu.sh`；`build.sh`、`verify.sh` 可选。
- 作业 ID：1–64 位小写字母、数字、连字符。
- 上传上限：压缩 64 MiB / 解压 256 MiB。
- `build_s`、`npu_s` 是阶段超时预算（秒）。

## HTTP 接口

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/v1/status` | 池状态 + 自己未完成的作业 |
| GET | `/v1/jobs?limit=50` | 自己的作业列表 |
| GET | `/v1/jobs/{job}` | 作业状态 |
| POST | `/v1/jobs/{job}?build_s=60&npu_s=180` | 提交，body 为 `tar.gz` |
| GET | `/v1/jobs/{job}/artifacts` | 下载 `artifacts.tar.gz` |
| GET | `/v1/jobs/{job}/artifacts/list` | 列出产物文件 |
| GET | `/v1/whoami` | Token 信息 |
| GET | `/healthz` | 健康检查（无需 Token） |
| GET | `/v1/public/status` | 公开聚合状态（无需 Token，供看板使用） |
| GET | `/`、`/ui/assets/*` | 零依赖看板与静态资源 |

### 公开状态与看板

`/v1/public/status` 只返回聚合信息：槽位状态、队列长度、ETA、阶段分布。
它**不返回** owner、真实 job ID、notebook_id、物理板号、Cookie、OAuth 或
Owner Token；作业引用是稳定哈希。看板默认从 `ui/` 提供，直接打开
`https://<POOL_HOST>/pool/` 即可。

公开状态默认按来源 IP 限速 120 请求/分钟，可用环境变量
`B4POOL_PUBLIC_RATE_LIMIT` 调整。看板每 5 秒轮询一次。

提交示例（curl 可用时）：

```bash
curl -H "Authorization: Bearer $B4POOL_TOKEN" \
  -H "Content-Type: application/gzip" \
  --data-binary @staging.tar.gz \
  "$B4POOL_API_URL/v1/jobs/my-job-01?build_s=180&npu_s=300"
```

也可以发 JSON：

```json
{"build_s": 180, "npu_s": 300, "archive_b64": "H4sI..."}
```

## DNS / TLS Inspection

- 先正常解析 `<POOL_HOST>`；如果 DNS 被限制，可用 `--ip` 指定入口 IP，
  同时保留 TLS SNI 和证书校验。
- 如果代理用企业 CA 重签 TLS 且 Python 不信任该 CA：
  - 用 `--ca-file /path/to/corporate-ca.pem`，或
  - 用 `--insecure` 跳过传输层校验（Token 和 Owner 隔离仍然生效）。

## 限制与安全

- 每个 Token 有限速。
- 所有提交/下载记录写入 `api-audit.log`。
- 当前没有 cancel 端点；作业需要等它到终态，或换新 job ID 重跑。
- Token 只作用于自己的 owner，不能查看或操作他人作业。
- API 服务默认只监听池主机的 `127.0.0.1:8790`，公网入口由任意 TLS 反代
  （Tailscale、Caddy、Nginx、Cloudflare Tunnel）代理；也可以给 API 加
  `--tls-cert/--tls-key` 直接监听 HTTPS。见 [`NETWORK.md`](NETWORK.md)。

## 维护命令

```bash
# 签发（示例：7 天）
b4pool_api.py token issue --owner <owner> --ttl 604800 --label <label>

# 查看
b4pool_api.py token list

# 吊销（按 token_id 前缀）
b4pool_api.py token revoke <prefix>
```

服务：

```bash
systemctl status b4pool-api
systemctl restart b4pool-api
journalctl -u b4pool-api -n 50 --no-pager
```

## 与 SSH 入口的关系

SSH 入口继续保留，适合有完整出站网络的环境：

```text
<POOL_HOST>:8443（TLS 终止 TCP + ProxyCommand）
```

HTTPS API 是给受限环境的补充入口，两者共用同一个队列和产物目录。
