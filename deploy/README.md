# systemd 部署示例

这些 unit 是当前池的**示例**，默认用户/路径是：

```text
User=b4pool
Home=/home/b4pool
Kit=/home/b4pool/.local/share/910b4-pool
Config=/home/b4pool/.config/b4pool/default
```

换用户或路径时，把 unit 里的 `/home/b4pool` 全部替换成你的路径。

## 1. 安装 kit

```bash
sudo -u b4pool mkdir -p ~/.local/share/910b4-pool ~/.config/b4pool/default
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

## 2. 安装 unit

```bash
sudo cp deploy/systemd/b4pool-coordinator.service /etc/systemd/system/
sudo cp deploy/systemd/b4pool-api.service /etc/systemd/system/
sudo cp deploy/systemd/b4pool-refresh.service /etc/systemd/system/
sudo cp deploy/systemd/b4pool-refresh.timer /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now b4pool-coordinator.service
sudo systemctl enable --now b4pool-api.service
sudo systemctl enable --now b4pool-refresh.timer
```

可选的 B 路 personal 续租检查（先看 [`../kit/personal/README.md`](../kit/personal/README.md)）：

```bash
sudo cp deploy/systemd/b4pool-personal-renew.service /etc/systemd/system/
sudo cp deploy/systemd/b4pool-personal-renew.timer /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now b4pool-personal-renew.timer
```

## 3. 检查

```bash
systemctl status b4pool-coordinator.service --no-pager
systemctl status b4pool-api.service --no-pager
systemctl list-timers b4pool-refresh.timer --no-pager
curl -fsS http://127.0.0.1:8790/healthz
```

## 4. 用户级替代方案

`kit/pool/b4pool@.service` 是用户级模板，使用 `%h` 和 `%i`，适合放在
`~/.config/systemd/user/`：

```bash
mkdir -p ~/.config/systemd/user
cp kit/pool/b4pool@.service ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now b4pool@default.service
```

它读取 `~/.config/b4pool/default/pool.json` 和可选的
`~/.config/b4pool/default/service.env`。

## 5. 刷新脚本

`b4pool-refresh.service` 调用 `deploy/refresh-all.sh`，遍历
`~/.config/b4pool/default/accounts/*.oauth` 并刷新每个账号。它不会打印 Token。

如果某个账号返回 `REFRESH_TOKEN_ERROR`，说明 refresh token 已服务端失效；
需要重新登录 GitCode 并导出完整 Cookie，不是脚本能修复的。

## 6. TLS 入口

API 默认只监听 `127.0.0.1:8790`，可以：

- 由 Tailscale/Cloudflare/Caddy/Nginx 终止 TLS；
- 或者给 API 直接加证书：

```bash
python3 api/b4pool_api.py serve \
  --config ~/.config/b4pool/default/pool.json \
  --bind 0.0.0.0 --port 8790 \
  --tls-cert /etc/b4pool/fullchain.pem \
  --tls-key /etc/b4pool/privkey.pem
```

`deploy/Caddyfile.example` 和 `deploy/nginx-pool.conf.example` 是最小反代示例。
完整方案见 [`../docs/NETWORK.md`](../docs/NETWORK.md)，逐方案安装/验收步骤见
[`../docs/NETWORK-RUNBOOK.md`](../docs/NETWORK-RUNBOOK.md)。

`deploy/network/` 还包含：

- `gen-selfsigned.sh`：局域网 CA + 服务端证书（含 SAN）；
- `check-entry.sh` / `check-entry.ps1`：从客户端验收入口；
- `cloudflared-config.example.yml`：Cloudflare Tunnel 配置；
- `sshd-b4pool.conf.example` / `authorized_keys.example`：SSH forced command。
