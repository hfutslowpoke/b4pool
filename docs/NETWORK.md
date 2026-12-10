# 入口与网络：Tailscale 不是硬依赖

> 结论：仓库代码只要求两件事：
>
> 1. 池主机能出站访问 GitCode；
> 2. 使用者能访问一个 **HTTPS base URL**（推荐）或一个 **SSH 入口**。
>
> Tailscale 只是把 HTTPS 做到池主机的一种方式，不是代码依赖。你完全可以用
> Caddy、Nginx、Cloudflare Tunnel、局域网自签证书，甚至只用 SSH。
>
> 本文是方案对照。想直接照着命令做，见
> [`NETWORK-RUNBOOK.md`](NETWORK-RUNBOOK.md)；里面有每个方案的安装、DNS、
> 防火墙、验收和排错步骤，以及池主机到 GitCode 的出站/代理说明。

## 1. 最小拓扑

```text
使用者
  │  HTTPS 或 SSH
  ▼
TLS 入口（任选）
  │  127.0.0.1:8790 或 127.0.0.1:2222
  ▼
b4pool_api.py / sshd
  │
  ▼
coordinator → GitCode Notebook
```

API 本身默认只监听 `127.0.0.1:8790`，不直接暴露公网。入口层负责：

- TLS 证书；
- 访问控制/防火墙；
- 可选的路径前缀（例如 `/pool`）。

## 2. 方案对照

| 方案 | 需要什么 | 使用者要装客户端吗 | 适合 |
|---|---|---|---|
| Tailscale Funnel | Tailscale 账号 | 不要，走公网 HTTPS | 没有公网 IP、想快速拿到 HTTPS |
| Tailscale Serve | Tailscale 账号，使用者加入 tailnet | 要 | 小团队内网 |
| Cloudflare Tunnel | Cloudflare 域名 + `cloudflared` | 不要 | 家庭/公司网络无公网 IP |
| Caddy + 域名 | 域名、443 可达 | 不要 | 有 VPS/公网 IP |
| Nginx + Let's Encrypt | 域名、443 可达 | 不要 | 已有 Nginx |
| 局域网 + Caddy internal CA | 局域网、Caddy | 要信任内部 CA | 同一实验室/办公室 |
| API 直接 TLS | 证书文件 | 要信任证书 | 单机或内网 |
| 只用 SSH | SSH 可达 | 不要 HTTPS | 有完整出站 SSH 的环境 |

## 3. Tailscale（可选）

安装并登录：

```bash
curl -fsSL https://tailscale.com/install.sh | sh
sudo tailscale up
tailscale status
```

### 3.1 Funnel：公网 HTTPS，不需要使用者装 Tailscale

```bash
# 挂到根路径：https://<node>.<tailnet>.ts.net/
sudo tailscale funnel --bg 443 http://127.0.0.1:8790

# 或挂到 /pool：https://<node>.<tailnet>.ts.net/pool/
sudo tailscale funnel --bg --set-path /pool 443 http://127.0.0.1:8790
```

客户端：

```bash
export B4POOL_API_URL="https://<node>.<tailnet>.ts.net/pool"
```

如果挂在根路径，把 `/pool` 去掉。API 会同时接受 `/` 和 `/pool` 前缀。

### 3.2 Serve：只在 tailnet 内

```bash
sudo tailscale serve --bg 443 http://127.0.0.1:8790
```

使用者需要加入同一个 tailnet 并安装 Tailscale 客户端。

SSH 入口（TLS 终止 TCP）：

```bash
sudo tailscale serve --bg --tcp 8443 tcp://127.0.0.1:2222
```

客户端配置见 [`TAILSCALE-CLIENT.md`](TAILSCALE-CLIENT.md)。

## 4. Caddy（推荐的自建 HTTPS）

Caddy 会自动申请 Let's Encrypt 证书：

```caddyfile
pool.example.com {
    encode gzip
    reverse_proxy 127.0.0.1:8790
}
```

启动：

```bash
sudo caddy run --config Caddyfile
# 或作为服务
sudo caddy start --config Caddyfile
```

仓库里有 [`../deploy/Caddyfile.example`](../deploy/Caddyfile.example)。

局域网不想用公网域名时，用内部 CA：

```caddyfile
https://pool.lan {
    tls internal
    reverse_proxy 127.0.0.1:8790
}
```

把 Caddy 的根证书分发给使用者，然后：

```bash
export B4POOL_API_URL="https://pool.lan"
python3 client/b4pool_http.py --ca-file /path/to/caddy-root.crt whoami
```

临时测试也可以 `--insecure`，但不要长期这样用。

## 5. Nginx + Let's Encrypt

```nginx
server {
    listen 443 ssl http2;
    server_name pool.example.com;

    ssl_certificate     /etc/letsencrypt/live/pool.example.com/fullchain.pem;
    ssl_certificate_key /etc/letsencrypt/live/pool.example.com/privkey.pem;

    client_max_body_size 80m;

    location / {
        proxy_pass http://127.0.0.1:8790;
        proxy_http_version 1.1;
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_read_timeout 300s;
    }
}
```

完整示例见 [`../deploy/nginx-pool.conf.example`](../deploy/nginx-pool.conf.example)。
`client_max_body_size` 要大于 64 MiB 上传上限。

## 6. Cloudflare Tunnel

适合没有公网 IP、也不想开端口的环境：

```bash
cloudflared tunnel login
cloudflared tunnel create b4pool
cloudflared tunnel route dns b4pool pool.example.com
cloudflared tunnel run --url http://127.0.0.1:8790 b4pool
```

然后在 Cloudflare DNS 里把 `pool.example.com` 指向这个 tunnel。使用者只需要：

```bash
export B4POOL_API_URL="https://pool.example.com"
```

注意：Cloudflare 免费计划请求体上限约 100 MB，64 MiB 压缩包通常可用；
如果代理层还有更小限制，大文件建议用 SSH 入口。

## 7. 局域网：不用 Tailscale，也不用公网域名

### 7.1 Caddy internal CA

见上面 Caddy 的 `tls internal`。把 Caddy 根证书给使用者：

```bash
# 池主机
caddy trust
# 或找到 root.crt 后分发
```

客户端用 `--ca-file`。

### 7.2 API 直接 TLS

`b4pool_api.py` 支持直接加载证书：

```bash
python3 api/b4pool_api.py serve \
  --config ~/.config/b4pool/default/pool.json \
  --bind 0.0.0.0 --port 8790 \
  --tls-cert /etc/b4pool/fullchain.pem \
  --tls-key /etc/b4pool/privkey.pem
```

客户端：

```bash
export B4POOL_API_URL="https://<POOL_HOST>:8790"
python3 client/b4pool_http.py --ca-file /etc/b4pool/ca.crt whoami
```

自签证书可以用 `--insecure` 临时跳过校验；生产环境应分发 CA 或使用正式证书。

> 直接把 8790 暴露到公网时，至少要有防火墙白名单和强 Token；更推荐前面加
> Caddy/Nginx。

## 8. 只用 SSH（完全不用 HTTPS API）

如果使用者能 SSH 到池主机，可以只用 forced command：

```bash
python3 kit/pool/b4pool.py --ssh b4-pool status
python3 kit/pool/b4pool.py --ssh b4-pool submit my-job ./staging
python3 kit/pool/b4pool.py --ssh b4-pool job my-job
python3 kit/pool/b4pool.py --ssh b4-pool fetch my-job artifacts.tar.gz
```

SSH 入口可以是：

- 局域网直连 `22`/`2222`；
- Tailscale SSH/Serve；
- 公司 VPN；
- 反向 SSH 隧道。

这种方式不需要 API 的 HTTPS，也不需要 Tailscale；但要求使用者的网络允许 SSH。

## 9. 选择建议

```text
有公网 IP + 域名        → Caddy/Nginx + Let's Encrypt
没有公网 IP             → Tailscale Funnel 或 Cloudflare Tunnel
只在小团队内            → Tailscale Serve 或局域网 Caddy internal CA
只能 SSH                 → SSH forced command
```

每个方案的完整命令：

| 方案 | Runbook |
|---|---|
| 公网域名 + Caddy/Nginx | [`NETWORK-RUNBOOK.md`](NETWORK-RUNBOOK.md) 第 3 节 |
| Cloudflare Tunnel | [`NETWORK-RUNBOOK.md`](NETWORK-RUNBOOK.md) 第 4 节 |
| Tailscale Funnel/Serve | [`NETWORK-RUNBOOK.md`](NETWORK-RUNBOOK.md) 第 5 节 |
| 局域网 | [`NETWORK-RUNBOOK.md`](NETWORK-RUNBOOK.md) 第 6 节 |
| 只用 SSH | [`NETWORK-RUNBOOK.md`](NETWORK-RUNBOOK.md) 第 7 节 |

## 10. 常见问题

| 现象 | 原因/处理 |
|---|---|
| `API URL must start with https://` | 客户端只接受 HTTPS；先加 TLS 入口 |
| 证书名不匹配 | 用证书上的域名访问，或 `--ip` 指定解析地址但保留 SNI |
| 企业代理重签 TLS | `--ca-file` 指向企业 CA，或临时 `--insecure` |
| `/pool` 404 | 反向代理没有保留路径，或 Tailscale 没加 `--set-path /pool` |
| 上传 413 | Nginx `client_max_body_size` 太小，或 Cloudflare 请求体限制 |
| 看板打不开但 API 正常 | 确认 `/` 或 `/pool/` 也被反代到 8790 |
| 公网能访问 8790 明文 | 立即改为只监听 `127.0.0.1` 或加防火墙 |

## 11. 仓库里有什么/没有什么

有：

- 任意 HTTPS 反向代理都能用的 API；
- 可选 `--tls-cert` / `--tls-key`；
- Caddy/Nginx/Cloudflare 示例；
- 局域网证书生成脚本；
- 入口验收脚本（Linux/macOS/Windows）；
- SSH forced command 示例；
- 逐方案的完整 runbook。

完整步骤见 [`NETWORK-RUNBOOK.md`](NETWORK-RUNBOOK.md)。

没有：

- Tailscale 账号、密钥或 ACL；
- 证书、域名、真实主机名；
- 任何必须安装的 VPN 配置。

所以别人下载仓库后，**不需要“再配置一个 Tailscale 文件”**；只需要选一个
入口方案，把 `B4POOL_API_URL` 指向它。
