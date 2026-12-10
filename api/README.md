# HTTPS 作业 API

`api/b4pool_api.py` 是一个纯标准库的 HTTP 服务，复用 coordinator 的
`jobs.sqlite` 和产物目录。客户端统一放在
[`../client/b4pool_http.py`](../client/b4pool_http.py)。同一个服务还提供
零依赖看板（`../ui`）和无需 Token 的公开聚合状态。

## 1. 启动

```bash
~/.config/b4pool/default/.venv/bin/python api/b4pool_api.py serve \
  --config ~/.config/b4pool/default/pool.json \
  --bind 127.0.0.1 --port 8790
```

默认 Token 文件：`~/.config/b4pool/default/api-tokens.json`。
默认审计日志：`~/.config/b4pool/default/api-audit.log`。

生产环境用 `deploy/systemd/b4pool-api.service`。

## 2. 发 Token

```bash
~/.config/b4pool/default/.venv/bin/python api/b4pool_api.py token issue \
  --owner alice --ttl 604800 --label alice
```

输出只显示一次明文 Token；服务端只存 SHA-256。把 Token 私下发给使用者。

其他命令：

```bash
... token list
... token revoke <token_id_prefix>
```

## 3. 端点

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/healthz` | 健康检查 |
| GET | `/v1/whoami` | Token 信息 |
| GET | `/v1/status` | 池状态 + 自己未完成作业 |
| GET | `/v1/jobs?limit=50` | 自己的作业列表 |
| GET | `/v1/jobs/{job}` | 作业状态 |
| POST | `/v1/jobs/{job}?build_s=600&npu_s=900` | 提交 tar.gz |
| GET | `/v1/jobs/{job}/artifacts` | 下载产物 |
| GET | `/v1/jobs/{job}/artifacts/list` | 列出产物 |
| GET | `/v1/public/status` | 公开聚合状态（无需 Token，供看板） |
| GET | `/`、`/ui/assets/*` | 看板与静态资源 |

公开状态只包含槽位/队列/ETA 聚合数据；owner、真实 job ID、notebook_id、
板号、Cookie 和 Token 都不会出现。作业引用是稳定哈希。机器可读契约见
[`public-status.schema.json`](public-status.schema.json)。

启动后打开 <http://127.0.0.1:8790/> 即可看看板；经 TLS 入口部署时通常是
`https://<POOL_HOST>/pool/`。入口可以是 Tailscale、Caddy、Nginx、
Cloudflare Tunnel 或局域网证书，见 [`../docs/NETWORK.md`](../docs/NETWORK.md)。

认证：

```http
Authorization: Bearer b4p_...
```

## 4. 客户端

```bash
python client/b4pool_http.py whoami
python client/b4pool_http.py status
python client/b4pool_http.py submit job-001 ./staging --build-sec 600 --npu-sec 900
python client/b4pool_http.py job job-001
python client/b4pool_http.py fetch job-001 artifacts/job-001.tar.gz
```

或者用 `client/` 下的模板（含环境变量和 Token 示例）。

## 5. 限制

- 压缩 ≤64 MiB，解压 ≤256 MiB。
- `build_s`、`npu_s` ≤3600。
- 每个 Token 默认 600 请求/分钟（60 秒窗口，按 token 统计）；可用环境变量 `B4POOL_RATE_LIMIT` 覆盖。
- 默认只在 `127.0.0.1` 监听；TLS 由任选入口终止，也可以给 API 加
  `--tls-cert/--tls-key` 直接 HTTPS。
- 不要直接把 8790 明文暴露到公网。
