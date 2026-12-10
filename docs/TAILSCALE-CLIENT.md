# Tailscale 固定入口（客户端，可选）

> Tailscale 不是硬依赖。如果你用 Caddy、Nginx、Cloudflare Tunnel 或局域网
> 证书，见 [`NETWORK.md`](NETWORK.md)。
>
> 本文只覆盖 Tailscale 入口的客户端配置；服务端 `serve/funnel` 命令见
> [`DEPLOY-FROM-SCRATCH.md`](DEPLOY-FROM-SCRATCH.md)。

## 1. 两种入口

| 入口 | 地址 | 适用 |
|---|---|---|
| HTTPS API | `https://<POOL_HOST>/pool` | 只允许 HTTP/HTTPS 的环境 |
| SSH | `<POOL_HOST>:8443` | 有完整出站网络、需要 shell |

`<POOL_HOST>` 是维护者给的 Tailscale DNS 名，例如
`<node>.<tailnet>.ts.net`。

## 2. HTTPS API

```bash
export B4POOL_API_URL="https://<POOL_HOST>/pool"
export B4POOL_TOKEN="b4p_..."
python3 client/b4pool_http.py whoami
```

不需要安装 Tailscale 客户端；浏览器/curl 只要能访问 443 即可。

## 3. SSH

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

如果 `openssl` 不可用，可以用 `ncat --ssl` 或维护者提供的其他 TLS 终止方式。

连接：

```bash
ssh b4-pool
```

登录后通常只能执行池协议（forced command），不是完整 shell。

## 4. 核对主机指纹

首次连接前向维护者确认：

```text
SHA256:<FINGERPRINT>
```

本机查看：

```bash
ssh-keygen -lf <(ssh-keyscan -p 8443 <POOL_HOST> 2>/dev/null)
```

指纹不符时不要继续，先联系维护者。

## 5. 常见问题

| 现象 | 原因 | 处理 |
|---|---|---|
| `Connection timed out` | 8443 被网络拦截 | 改用 HTTPS API |
| `kex_exchange_identification: Connection closed` | 代理做 TLS Inspection | 改用 HTTPS API |
| `Could not resolve hostname` | 没装/没登录 Tailscale | `tailscale up`、`tailscale status` |
| 证书错误 | 客户端时间/代理 CA | 校时；用 `--ca-file` |
| 401 | Owner Token 过期 | 向维护者换新 Token |

## 6. 服务端参考

```bash
# HTTPS 443 → 本机 API 8790
sudo tailscale serve --bg 443 http://127.0.0.1:8790
# 或公网 Funnel
sudo tailscale funnel --bg 443 http://127.0.0.1:8790

# SSH TLS 终止 8443 → 本机 2222
sudo tailscale serve --bg --tcp 8443 tcp://127.0.0.1:2222
```

不要把 8790 直接暴露到公网。
