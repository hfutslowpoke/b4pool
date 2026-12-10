# 网络入口示例

这些文件配合 [`../../docs/NETWORK-RUNBOOK.md`](../../docs/NETWORK-RUNBOOK.md)
使用。选一个方案，按 runbook 复制命令；不要把真实域名、IP、Token 或证书提交
到仓库。

| 文件 | 用途 | 方案 |
|---|---|---|
| [`../../deploy/Caddyfile.example`](../Caddyfile.example) | 公网 HTTPS / 局域网内部 CA | A / D |
| [`../../deploy/nginx-pool.conf.example`](../nginx-pool.conf.example) | Nginx + Let's Encrypt | A |
| [`cloudflared-config.example.yml`](cloudflared-config.example.yml) | Cloudflare Tunnel ingress | B |
| [`gen-selfsigned.sh`](gen-selfsigned.sh) | 生成局域网 CA + 服务端证书（含 SAN） | D |
| [`check-entry.sh`](check-entry.sh) | 从客户端验收 HTTPS 入口 | 全部 |
| [`check-entry.ps1`](check-entry.ps1) | Windows 验收入口 | 全部 |
| [`sshd-b4pool.conf.example`](sshd-b4pool.conf.example) | sshd 公钥/禁用转发加固 | E |
| [`authorized_keys.example`](authorized_keys.example) | 每个 key 绑定 owner 的 forced command | E |

## 快速使用

```bash
# 1. 先确认本机后端
curl -fsS http://127.0.0.1:8790/healthz

# 2. 选方案，按 runbook 配 Caddy/cloudflared/Tailscale/sshd

# 3. 从客户端验收
bash deploy/network/check-entry.sh \
  --url https://<POOL_HOST>/pool \
  --token b4p_...
```

局域网自签：

```bash
sudo bash deploy/network/gen-selfsigned.sh \
  --host pool.lan --ip 192.168.1.50 --out /etc/b4pool/tls

bash deploy/network/check-entry.sh \
  --url https://pool.lan \
  --ca-file /etc/b4pool/tls/ca.crt \
  --token b4p_...
```

Windows：

```powershell
.\deploy\network\check-entry.ps1 -Url https://<POOL_HOST>/pool -Token b4p_...
```

## 安全提醒

- `gen-selfsigned.sh` 生成的 `ca.key` 只留在池主机，不要分发。
- `check-entry.sh`/`check-entry.ps1` 不会打印 Token；仍不要把命令行历史贴到
  公开 issue。
- 这些脚本是示例，执行 `sudo` 前先读一遍。
