# 网络入口 runbook：从零到 whoami 成功

> 本文假设 `b4pool-api` 已经能在池主机上跑起来，并且本机
> `curl http://127.0.0.1:8790/healthz` 返回 `{"ok": true}`。
>
> 这里的目标不是讲原理，而是让另一个维护者或 agent **照着复制命令就能把
> 入口配通**。所有域名、IP、Token 都用占位符；不要把真实值提交到仓库。

## 0. 先确认后端

在池主机（WSL/Linux）上：

```bash
# API 和 coordinator 是否活着
systemctl status b4pool-api b4pool-coordinator --no-pager

# 本机健康检查
curl -fsS http://127.0.0.1:8790/healthz

# 看板和公开状态
curl -fsS http://127.0.0.1:8790/v1/public/status | head -40
```

如果这里就不通，先修 API/coordinator，不要配入口。

签一个测试 Token：

```bash
python3 api/b4pool_api.py token issue \
  --owner testuser --ttl 86400 --label entry-test
```

把输出里的 `b4p_...` 记下来，后面验收用。

## 1. 60 秒选型

```text
有公网 IP + 自己的域名？
  ├─ 是 → 方案 A：Caddy 或 Nginx + Let's Encrypt
  └─ 否
      ├─ 有 Cloudflare 域名 → 方案 B：Cloudflare Tunnel
      ├─ 有 Tailscale 账号 → 方案 C：Tailscale Funnel/Serve
      ├─ 只在同一局域网 → 方案 D：Caddy internal CA 或 API 直接 TLS
      └─ 只能 SSH → 方案 E：SSH forced command
```

| 方案 | 需要 | 使用者装客户端 | 公网 | 推荐场景 |
|---|---|---|---|---|
| A Caddy/Nginx | 域名、公网 80/443 | 否 | 是 | 有 VPS/公网 IP |
| B Cloudflare Tunnel | Cloudflare 域名 | 否 | 是 | 家里/公司无公网 IP |
| C Tailscale Funnel | Tailscale 账号 | 否 | 是 | 快速拿 HTTPS |
| C Tailscale Serve | Tailscale 账号 | 是 | 否 | 小团队 tailnet |
| D LAN TLS | 局域网、内部 CA | 信任 CA | 否 | 实验室/办公室 |
| E SSH | SSH 可达 | 否 | 视网络 | 只能 SSH 的环境 |

不管选哪个，最后客户端都只认：

```bash
export B4POOL_API_URL="https://<你的入口>"
export B4POOL_TOKEN="b4p_..."
```

## 2. 通用准备

### 2.1 端口

| 端口 | 用途 | 建议暴露 |
|---|---|---|
| 80 | ACME HTTP-01 / 跳转 | 公网（仅 Caddy/Nginx） |
| 443 | HTTPS API/看板 | 公网或 tailnet |
| 8790 | API 明文 | 只监听 `127.0.0.1` |
| 22/2222 | SSH | 局域网/VPN/tailnet |
| 8443 | TLS 终止的 SSH | 可选 |

### 2.2 不要让 8790 明文上公网

API 默认：

```bash
--bind 127.0.0.1 --port 8790
```

只有两种例外：

1. 前面有 Caddy/Nginx/Cloudflare/Tailscale 终止 TLS；
2. 你在局域网内直接给 API 加 `--tls-cert/--tls-key`，并且防火墙只放行内网。

### 2.3 先验证本机

```bash
curl -fsS http://127.0.0.1:8790/healthz
```

不通就不要往下走。

### 2.4 池主机 → GitCode 的出站通信

入口是“别人怎么进来”；池主机自己还要能出去：

```text
池主机  ── HTTPS 443 ──►  web-api.gitcode.com    创建/停止/刷新 Token
        └─ HTTPS/WSS ──►  aihub-run.gitcode.com  Jupyter Contents + Kernel
```

- 只需要出站 TCP 443；GitCode 不会主动连回池主机。
- 测连通性：

```bash
curl -fsS -o /dev/null -w 'web-api %{http_code}\n' https://web-api.gitcode.com/
curl -fsS -o /dev/null -w 'aihub   %{http_code}\n' https://aihub-run.gitcode.com/
```

- 需要代理时：

```bash
export HTTPS_PROXY="http://<PROXY_HOST>:<PORT>"
export HTTP_PROXY="http://<PROXY_HOST>:<PORT>"
export NO_PROXY="127.0.0.1,localhost"
```

Jupyter/WebSocket 客户端优先读 `GITCODE_PROXY`，否则读 `HTTPS_PROXY`；
创建/停止/刷新 Token 走 `requests`，使用标准 `HTTPS_PROXY`/`HTTP_PROXY`。
如果 GitCode 必须直连、不能走代理：

```bash
export GITCODE_NO_PROXY=1
```

- 公司代理重签 TLS 时，给 Python 指企业 CA：

```bash
export REQUESTS_CA_BUNDLE=/path/to/corporate-ca.pem
export SSL_CERT_FILE=/path/to/corporate-ca.pem
```

- 不要用 `verify=False` 绕过；先解决 DNS/代理/CA。
- 如果 `web-api` 通、`aihub` 不通，通常是 WebSocket/代理白名单问题；
  见 [`TROUBLESHOOTING.md`](TROUBLESHOOTING.md)。

## 3. 方案 A：公网域名 + Caddy（推荐）

适用：有公网 IP、能把域名 A/AAAA 指过来、能开 80/443。

### A1. DNS

在域名服务商添加：

```text
A    pool.example.com    <PUBLIC_IP>
AAAA pool.example.com    <PUBLIC_IPV6>   # 可选
```

检查：

```bash
dig +short pool.example.com
# Windows 没有 dig 时：
nslookup pool.example.com
```

应该返回你的公网 IP。DNS 没生效前 Caddy 申请证书会失败。

### A2. 安装 Caddy（Ubuntu/Debian）

```bash
sudo apt install -y debian-keyring debian-archive-keyring apt-transport-https curl
curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/gpg.key' \
  | sudo gpg --dearmor -o /usr/share/keyrings/caddy-stable-archive-keyring.gpg
curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/debian.deb.txt' \
  | sudo tee /etc/apt/sources.list.d/caddy-stable.list
sudo apt update
sudo apt install -y caddy
```

其他系统见 Caddy 官方安装页；核心是拿到 `caddy` 命令和 systemd 服务。

### A3. Caddyfile

```bash
sudo tee /etc/caddy/Caddyfile >/dev/null <<'EOF'
pool.example.com {
    encode gzip
    reverse_proxy 127.0.0.1:8790
}
EOF
```

如果你想同时支持 `/pool` 前缀：

```caddyfile
pool.example.com {
    handle_path /pool/* {
        reverse_proxy 127.0.0.1:8790
    }
    handle {
        reverse_proxy 127.0.0.1:8790
    }
}
```

两种都可以；API 自己也会去掉 `/pool` 前缀。

### A4. 启动/重载

```bash
sudo systemctl enable --now caddy
sudo systemctl reload caddy
sudo systemctl status caddy --no-pager
```

看日志：

```bash
journalctl -u caddy -n 80 --no-pager
```

### A5. 防火墙

```bash
sudo ufw allow 80/tcp
sudo ufw allow 443/tcp
sudo ufw status
```

云厂商安全组同样要放行 80/443。

### A6. 验收

```bash
curl -fsS https://pool.example.com/healthz
curl -fsS https://pool.example.com/v1/public/status | head -20
```

浏览器打开：

```text
https://pool.example.com/
```

### A7. 客户端

```bash
export B4POOL_API_URL="https://pool.example.com"
export B4POOL_TOKEN="b4p_..."
python3 client/b4pool_http.py whoami
python3 client/b4pool_http.py status
```

### A8. 证书续期

Caddy 自动续期，不需要 cron。确认：

```bash
sudo systemctl status caddy --no-pager
journalctl -u caddy -n 50 --no-pager | grep -i certificate
```

### A9. 注意

- 域名如果开了 Cloudflare 代理（橙云），Caddy 可能拿不到 HTTP-01 证书；
  改用 Cloudflare Tunnel，或先把橙云改成 DNS-only。
- 不要把 8790 直接暴露到公网。
- `client_max_body_size` 在 Caddy 默认足够 64 MiB；Nginx 见下文。

### A10. 如果已经有 Nginx

先建一个 HTTP 入口，让 certbot 能完成 HTTP-01，再自动升级到 HTTPS：

```bash
sudo apt install -y nginx certbot python3-certbot-nginx
sudo systemctl enable --now nginx

sudo tee /etc/nginx/conf.d/b4pool.conf >/dev/null <<'EOF'
server {
    listen 80;
    server_name pool.example.com;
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
EOF

sudo nginx -t
sudo systemctl reload nginx

# 申请证书并让 certbot 改 Nginx 配置
sudo certbot --nginx -d pool.example.com
```

完成后可以对照 [`../deploy/nginx-pool.conf.example`](../deploy/nginx-pool.conf.example)
检查 443 配置。示例已经包含：

- `client_max_body_size 80m`（大于 64 MiB 上传上限）；
- `proxy_read_timeout 300s`；
- `X-Forwarded-For` / `X-Forwarded-Proto`。

证书续期由 certbot 的 systemd timer 处理：

```bash
systemctl list-timers 'certbot*' --no-pager
```

如果要用 `/pool` 前缀，把 `location /` 改成：

```nginx
location /pool/ {
    proxy_pass http://127.0.0.1:8790/;
    proxy_http_version 1.1;
    proxy_set_header Host $host;
    proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
    proxy_set_header X-Forwarded-Proto $scheme;
}
```

注意 `proxy_pass` 末尾的 `/` 会剥掉 `/pool/` 前缀；API 本身也能处理 `/pool`。

## 4. 方案 B：Cloudflare Tunnel（无公网 IP）

适用：域名托管在 Cloudflare，池主机能出站访问 443，但不想开入站端口。
域名需要先把 NS 接到 Cloudflare；如果只是 DNS-only 也可以，但 Tunnel 的
CNAME 仍由 Cloudflare 管理。

### B1. 安装 cloudflared（Ubuntu/Debian）

```bash
sudo mkdir -p --mode=0755 /usr/share/keyrings
curl -fsSL https://pkg.cloudflare.com/cloudflare-main.gpg \
  | sudo tee /usr/share/keyrings/cloudflare-main.gpg >/dev/null
echo 'deb [signed-by=/usr/share/keyrings/cloudflare-main.gpg] https://pkg.cloudflare.com/cloudflared any main' \
  | sudo tee /etc/apt/sources.list.d/cloudflared.list
sudo apt update
sudo apt install -y cloudflared
```

### B2. 登录并创建 tunnel

```bash
cloudflared tunnel login
cloudflared tunnel create b4pool
```

命令会输出一个 UUID，并在 `~/.cloudflared/<UUID>.json` 生成凭据。记下 UUID。

### B3. 配置文件

```bash
sudo mkdir -p /etc/cloudflared
sudo cp ~/.cloudflared/<TUNNEL_UUID>.json /etc/cloudflared/
sudo chmod 600 /etc/cloudflared/<TUNNEL_UUID>.json
sudo tee /etc/cloudflared/config.yml >/dev/null <<'EOF'
tunnel: <TUNNEL_UUID>
credentials-file: /etc/cloudflared/<TUNNEL_UUID>.json
ingress:
  - hostname: pool.example.com
    service: http://127.0.0.1:8790
  - service: http_status:404
EOF
```

仓库里的示例：[`../deploy/network/cloudflared-config.example.yml`](../deploy/network/cloudflared-config.example.yml)。

### B4. DNS

```bash
cloudflared tunnel route dns b4pool pool.example.com
```

这会在 Cloudflare DNS 里创建 CNAME。

### B5. 安装为服务

```bash
sudo cloudflared service install
sudo systemctl enable --now cloudflared
sudo systemctl status cloudflared --no-pager
```

### B6. 验收

```bash
curl -fsS https://pool.example.com/healthz
curl -fsS https://pool.example.com/v1/public/status | head -20
```

看日志：

```bash
journalctl -u cloudflared -n 80 --no-pager
```

### B7. 客户端

```bash
export B4POOL_API_URL="https://pool.example.com"
export B4POOL_TOKEN="b4p_..."
python3 client/b4pool_http.py whoami
```

### B8. 注意

- 不需要开 80/443 入站。
- Cloudflare 免费计划请求体上限约 100 MB；64 MiB 压缩包通常可用。
- 如果 Tunnel 502，先确认本机 `curl http://127.0.0.1:8790/healthz` 正常。

## 5. 方案 C：Tailscale Funnel / Serve

适用：没有公网 IP，或者只想让 tailnet 内的人访问。

### C1. 安装并登录

```bash
curl -fsSL https://tailscale.com/install.sh | sh
sudo tailscale up
tailscale status
```

### C2. Funnel：公网 HTTPS，使用者不用装 Tailscale

```bash
sudo tailscale funnel --bg 443 http://127.0.0.1:8790
```

第一次使用 Funnel 时，Tailscale 会提示你在管理后台启用 HTTPS/Funnel；
按提示打开链接即可。

查看入口名：

```bash
tailscale status
```

通常是：

```text
https://<node>.<tailnet>.ts.net/
```

验收：

```bash
curl -fsS https://<node>.<tailnet>.ts.net/healthz
```

### C3. 挂到 `/pool`

```bash
sudo tailscale funnel --bg --set-path /pool 443 http://127.0.0.1:8790
```

客户端：

```bash
export B4POOL_API_URL="https://<node>.<tailnet>.ts.net/pool"
```

### C4. Serve：只在 tailnet 内

```bash
sudo tailscale serve --bg 443 http://127.0.0.1:8790
```

使用者需要安装 Tailscale 并加入同一个 tailnet。

### C5. SSH 入口

```bash
sudo tailscale serve --bg --tcp 8443 tcp://127.0.0.1:2222
```

客户端用 TLS 终止 TCP 的配置，见
[`TAILSCALE-CLIENT.md`](TAILSCALE-CLIENT.md)。

### C6. 注意

- Funnel 是公网入口，仍然要靠 `b4p_...` Token 做鉴权。
- 可以在 Tailscale ACL 里限制哪些人能访问 443。
- 不要把 Funnel 和明文 8790 同时暴露。

## 6. 方案 D：局域网

适用：同一实验室/办公室，不想用公网域名。

### D1. Caddy internal CA

DNS 或 hosts：

```text
192.168.1.50    pool.lan
```

没有内网 DNS 时，直接改客户端 hosts：

```text
# Windows: C:\Windows\System32\drivers\etc\hosts
# Linux/macOS: /etc/hosts
192.168.1.50    pool.lan
```

Caddyfile：

```caddyfile
https://pool.lan {
    tls internal
    reverse_proxy 127.0.0.1:8790
}
```

启动后，找到 Caddy 根证书：

```bash
sudo find /var/lib/caddy ~/.local/share/caddy -name root.crt 2>/dev/null
```

典型路径：

```text
/var/lib/caddy/.local/share/caddy/pki/authorities/local/root.crt
~/.local/share/caddy/pki/authorities/local/root.crt
```

把 `root.crt` 发给使用者，按下面“信任 CA”安装。

### D2. API 直接 TLS（不用 Caddy）

生成局域网 CA + 服务端证书：

```bash
sudo bash deploy/network/gen-selfsigned.sh \
  --host pool.lan \
  --ip 192.168.1.50 \
  --out /etc/b4pool/tls
sudo chown -R b4pool:b4pool /etc/b4pool/tls
sudo chmod 600 /etc/b4pool/tls/ca.key /etc/b4pool/tls/server.key
```

启动 API：

```bash
python3 api/b4pool_api.py serve \
  --config ~/.config/b4pool/default/pool.json \
  --bind 0.0.0.0 --port 8790 \
  --tls-cert /etc/b4pool/tls/server.crt \
  --tls-key /etc/b4pool/tls/server.key
```

防火墙只放行内网：

```bash
sudo ufw allow from 192.168.1.0/24 to any port 8790 proto tcp
```

### D3. 信任 CA

Windows（管理员 PowerShell）：

```powershell
certutil -addstore -f Root .\ca.crt
```

Ubuntu/Debian：

```bash
sudo cp ca.crt /usr/local/share/ca-certificates/b4pool-local-ca.crt
sudo update-ca-certificates
```

macOS：

```bash
sudo security add-trusted-cert -d -r trustRoot \
  -k /Library/Keychains/System.keychain ca.crt
```

### D4. 客户端

```bash
export B4POOL_API_URL="https://pool.lan"
export B4POOL_CA_FILE="$PWD/ca.crt"
python3 client/b4pool_http.py whoami
```

也可以每次显式传 `--ca-file ./ca.crt`。

如果客户端不信任 CA，临时可以用 `--insecure` 验证连通性，但不要长期使用。

Windows 的 `check-entry.ps1` 在使用 `-CaFile` 时会自动加 `--ssl-no-revoke`，
因为 Windows `curl.exe` 走 Schannel，私有 CA 通常没有吊销端点。

## 7. 方案 E：只用 SSH

适用：使用者能 SSH 到池主机，完全不需要 HTTPS API。

### E1. 创建池用户

```bash
sudo adduser --disabled-password --gecos "" b4pool
sudo -iu b4pool
```

### E2. sshd 加固

```text
# /etc/ssh/sshd_config.d/60-b4pool.conf
PubkeyAuthentication yes
PasswordAuthentication no
KbdInteractiveAuthentication no
PermitRootLogin no
AllowUsers b4pool
AllowTcpForwarding no
X11Forwarding no
PermitTTY no
```

如果你的管理员也需要登录，删掉 `AllowUsers b4pool` 或改成包含管理员。

检查并重载：

```bash
sudo sshd -t
sudo systemctl reload ssh
```

### E3. authorized_keys（每个 key 绑定一个 owner）

使用者生成 key：

```bash
ssh-keygen -t ed25519 -f ~/.ssh/b4-pool-alice -C b4-pool-alice
cat ~/.ssh/b4-pool-alice.pub
```

维护者把公钥追加到 `/home/b4pool/.ssh/authorized_keys`，并在前面加 forced
command：

```text
restrict,command="/home/b4pool/.local/share/910b4-pool/kit/pool/b4pool.py --config /home/b4pool/.config/b4pool/default/pool.json request alice" ssh-ed25519 AAAA... alice
```

注意：

- `restrict` 会关闭 pty、端口转发等；
- 每个使用者的 command 里 owner 不同；
- 不要给同一个 key 多个 owner；
- 不要把私钥发给维护者。

权限：

```bash
sudo chown -R b4pool:b4pool /home/b4pool/.ssh
sudo chmod 700 /home/b4pool/.ssh
sudo chmod 600 /home/b4pool/.ssh/authorized_keys
```

### E4. 客户端 config

```sshconfig
Host b4-pool
    HostName <POOL_HOST>
    Port 2222
    User b4pool
    IdentityFile ~/.ssh/b4-pool-alice
    IdentitiesOnly yes
    StrictHostKeyChecking accept-new
```

### E5. 验收

```bash
python3 kit/pool/b4pool.py --ssh b4-pool status
python3 kit/pool/b4pool.py --ssh b4-pool submit my-job ./staging
python3 kit/pool/b4pool.py --ssh b4-pool job my-job
python3 kit/pool/b4pool.py --ssh b4-pool fetch my-job artifacts.tar.gz
```

### E6. 注意

- SSH 入口可以是局域网、VPN、Tailscale Serve 或反向隧道。
- 如果走 TLS 终止 TCP（例如 Tailscale 8443），客户端需要 `ProxyCommand`，
  见 [`POOL-ACCESS.md`](POOL-ACCESS.md)。
- 不要开 shell、不要开端口转发。

## 8. 客户端统一配置

Linux/macOS：

```bash
cp client/env.example.sh client/env.sh
# 编辑 B4POOL_API_URL / B4POOL_TOKEN / B4POOL_OWNER
source client/env.sh
python3 client/b4pool_http.py whoami
python3 client/b4pool_http.py status
```

Windows PowerShell：

```powershell
Copy-Item client/env.example.ps1 client/env.ps1
# 编辑 env.ps1
. .\client\env.ps1
python client/b4pool_http.py whoami
```

看板：

```text
https://<POOL_HOST>/
https://<POOL_HOST>/pool/
```

## 9. 入口验收清单

按顺序做：

```text
[ ] DNS 解析到入口
[ ] TCP 443 可连
[ ] TLS 证书域名匹配
[ ] GET /healthz = {"ok": true}
[ ] GET /v1/public/status 返回 JSON
[ ] GET /v1/whoami 带 Token 返回 owner
[ ] 看板 / 和 /pool/ 都能打开
[ ] submit 一个 smoke job
[ ] fetch 到 artifacts.tar.gz
[ ] 解压后看到 verified.txt
[ ] 重启 API/入口后仍然可用
```

一键检查：

```bash
bash deploy/network/check-entry.sh \
  --url https://<POOL_HOST>/pool \
  --token b4p_...
```

局域网自签：

```bash
bash deploy/network/check-entry.sh \
  --url https://pool.lan \
  --ca-file ./ca.crt \
  --token b4p_...
```

Windows：

```powershell
.\deploy\network\check-entry.ps1 -Url https://<POOL_HOST>/pool -Token b4p_...
```

## 10. 防火墙/端口速查

```bash
# 本机监听
ss -ltnp | grep -E '8790|443|80|2222'

# ufw
sudo ufw status verbose

# 本机健康
curl -fsS http://127.0.0.1:8790/healthz

# 外部 HTTPS
curl -fsS https://<POOL_HOST>/healthz
```

| 现象 | 检查 |
|---|---|
| 外部 443 不通 | 云安全组、ufw、Caddy/Nginx 是否监听 443 |
| 外部 80 不通 | ACME 申请会失败；放行 80 或改用 DNS-01 |
| 本机 8790 不通 | `systemctl status b4pool-api`、`journalctl` |
| 看板 404 | 反代是否把 `/` 转到 8790 |
| `/pool` 404 | 反代路径是否保留/剥离正确 |

## 11. 常见故障

| 现象 | 原因/处理 |
|---|---|
| `API URL must start with https://` | 客户端只接受 HTTPS；先配 TLS 入口 |
| `curl: (60) certificate verify failed` | 客户端不信任 CA；`--ca-file` 或安装根证书 |
| 证书名不匹配 | 用证书里的域名访问；自签证书要包含正确 SAN |
| Caddy 申请证书失败 | DNS 未生效、80/443 未放行、Cloudflare 橙云 |
| Cloudflare 502 | cloudflared 服务没起、config 路径/credentials 错、本机 API 不通 |
| Tailscale Funnel 404 | `tailscale funnel status`；`--set-path` 是否和 URL 一致 |
| `/pool` 404 | Caddy `handle_path`/Nginx `proxy_pass` 路径不对 |
| 上传 413 | Nginx `client_max_body_size` 太小 |
| SSH `Permission denied` | 公钥没加、forced command 路径错、`sshd -T` 检查 |
| SSH 能连但 `b4pool.py` 报错 | forced command 的 `--config`/owner 不对 |
| 公网能访问 8790 明文 | 立即改回 `127.0.0.1` 或加防火墙 |

## 12. 安全清单

```text
[ ] 8790 只监听 127.0.0.1，或只对局域网 + TLS 开放
[ ] 公网入口有 TLS
[ ] Owner Token 不写进仓库、日志、截图
[ ] Token 有有效期，泄露可 revoke
[ ] 防火墙只开必要端口
[ ] Caddy/Nginx/cloudflared/Tailscale 服务随系统启动
[ ] 证书续期正常
[ ] `api-audit.log` 不公开
[ ] SSH 只允许公钥，forced command，无 shell
```

## 13. Agent 快速路径

如果用户说“让这个池能被别人用”，按这个顺序：

1. 先确认本机：
   ```bash
   curl -fsS http://127.0.0.1:8790/healthz
   ```
2. 问清环境：
   - 有公网 IP + 域名？
   - 有 Cloudflare 域名？
   - 有 Tailscale？
   - 只局域网？
   - 只 SSH？
3. 选方案 A/B/C/D/E，照本文执行。
4. 用 `deploy/network/check-entry.sh` 验收。
5. 把最终 `B4POOL_API_URL` 和 Token **私下**给用户；
   不要把真实域名/IP/Token/证书提交到仓库。
6. 如果用户是自建，提醒他仍然需要：
   - GitCode 账号 Cookie/refresh token；
   - 一台能出站访问 GitCode 的主机；
   - 一个 TLS 入口（或只用 SSH）。

## 14. 相关文件

```text
docs/NETWORK.md                         入口方案总览
docs/NETWORK-RUNBOOK.md                 本文
docs/TAILSCALE-CLIENT.md                Tailscale 客户端
docs/TAILSCALE-RECOVERY.md              Tailscale 故障恢复
docs/POOL-ACCESS.md                     HTTPS/SSH 接入
deploy/Caddyfile.example                 Caddy 示例
deploy/nginx-pool.conf.example           Nginx 示例
deploy/network/cloudflared-config.example.yml
deploy/network/gen-selfsigned.sh         局域网 CA/证书生成
deploy/network/check-entry.sh            入口验收脚本
deploy/network/check-entry.ps1           Windows 入口验收
deploy/network/sshd-b4pool.conf.example  sshd 加固示例
deploy/network/authorized_keys.example   forced command 示例
```
