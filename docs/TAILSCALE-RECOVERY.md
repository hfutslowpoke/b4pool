# Tailscale 入口恢复

> 仅适用于选择 Tailscale 的部署；其他入口见 [`NETWORK.md`](NETWORK.md)。
>
> 固定入口 `/pool` 或 8443 突然不可用时，按顺序检查。
> 本文用 `<POOL_HOST>` / `<NODE>` 占位；实际值由维护者提供。

## 1. 先确认哪一层坏了

```bash
# 本机 API 是否活着
curl -fsS http://127.0.0.1:8790/healthz

# Tailscale 节点状态
tailscale status

# 入口配置
tailscale serve status
tailscale funnel status
```

| 本机 API | Tailscale | 判断 |
|---|---|---|
| 正常 | 正常 | 入口/代理问题 |
| 正常 | 异常 | Tailscale 掉线/登录失效 |
| 异常 | 正常 | coordinator/API 服务问题 |
| 异常 | 异常 | 主机/网络/WSL 问题 |

## 2. Tailscale 掉线

```bash
sudo systemctl status tailscaled --no-pager
sudo systemctl restart tailscaled
tailscale up
tailscale status
tailscale netcheck
```

Windows 上：

```powershell
Get-Service Tailscale
Restart-Service Tailscale
tailscale status
```

如果节点显示 `offline`：

- 检查主机是否休眠/断网；
- 检查 Tailscale 账号是否被登出；
- 检查 tailnet ACL 是否禁止该节点。

## 3. 入口配置丢失

```bash
# HTTPS API（二选一）
sudo tailscale serve --bg 443 http://127.0.0.1:8790
sudo tailscale funnel --bg 443 http://127.0.0.1:8790

# SSH TLS 终止
sudo tailscale serve --bg --tcp 8443 tcp://127.0.0.1:2222

tailscale serve status
tailscale funnel status
```

Tailscale 的 serve/funnel 配置通常持久化；如果重启后丢失，重新执行上面的命令。

## 4. 证书/DNS

```bash
tailscale cert <POOL_HOST>
tailscale status --json | head
```

- 确认 `<POOL_HOST>` 的 DNS 解析到 Tailscale 入口；
- 证书由 Tailscale 管理，不要手工替换；
- 企业代理重签 TLS 时，客户端用 `--ca-file`。

## 5. API/coordinator

```bash
systemctl status b4pool-api b4pool-coordinator --no-pager
journalctl -u b4pool-api -n 80 --no-pager
journalctl -u b4pool-coordinator -n 80 --no-pager
```

常见：

- `b4pool-api` 没监听 8790；
- `b4pool-coordinator` 因 `pool.json` 无效退出；
- 账号 Token 过期导致 coordinator 探测失败。

修复后：

```bash
sudo systemctl restart b4pool-coordinator b4pool-api
curl -fsS http://127.0.0.1:8790/healthz
```

## 6. SSH 入口

```bash
# 本机 sshd
ss -ltnp | grep 2222
systemctl status ssh --no-pager
```

- 确认 `tailscale serve --tcp 8443` 指向 `127.0.0.1:2222`；
- 确认客户端用 `ProxyCommand openssl s_client`；
- 指纹变化时先核对，不要盲目 `StrictHostKeyChecking=no`。

## 7. 恢复后验证

```bash
curl -fsS https://<POOL_HOST>/pool/healthz
curl -fsS -H "Authorization: Bearer $B4POOL_TOKEN" \
  https://<POOL_HOST>/pool/v1/whoami
ssh b4-pool
```

如果 HTTPS 仍被代理拦截，改用本机 `127.0.0.1:8790` 或局域网地址。
