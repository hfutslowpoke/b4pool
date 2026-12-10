# 部署样例（已脱敏）

本文是一份**示例部署记录**，用来展示各个组件如何拼起来，不是通用规范。
所有账号、主机、板号、指纹和日期都已替换为占位符；照抄前请换成你的环境。

通用建池步骤见 [`DEPLOY-FROM-SCRATCH.md`](DEPLOY-FROM-SCRATCH.md)。

> 这份样例用 Tailscale 作为公网入口；它不是代码要求。换成 Caddy、Nginx、
> Cloudflare Tunnel 或局域网证书时，只需要把 `<POOL_HOST>` 换成对应域名。
> 见 [`NETWORK.md`](NETWORK.md)。

## 1. 架构

```text
Windows / Linux 主机                         <LAN_IP>
└─ 0.0.0.0:22022  TCP 转发（可选）
   └─ 127.0.0.1:2222  WSL localhost 转发
      └─ Ubuntu 22.04 (WSL2)
         ├─ sshd :2222（仅公钥，forced command）
         └─ systemd: b4pool-coordinator.service
            └─ HTTPS/WSS → GitCode AIHub 910B4 Notebook
```

- WSL 发行版：`Ubuntu-22.04`，systemd 已启用。
- 池服务：`b4pool-coordinator.service`，配置在 `/home/b4pool/.config/b4pool/default/`。
- SSH 服务用户：`b4pool`；端口 `2222`（WSL 内），Windows 对外示例为 `22022`。
- 公钥登录后只能执行池协议（`b4pool.py ... request <owner>`），没有 shell。
- 主机指纹在首次连接时由维护者提供，不要写死在公开文档里。

## 2. 入口

| 使用位置 | 地址示例 | 端口 |
|---|---|---|
| 本机 / 本机代理 | `127.0.0.1` | `22022` |
| 同一局域网 | `<LAN_IP>` | `22022` |
| 公网固定入口（Tailscale Funnel） | `<POOL_HOST>` | `8443` |
| 公网 HTTPS 作业接口 | `https://<POOL_HOST>/pool` | `443` |
| 公开看板 | `https://<POOL_HOST>/pool/` | `443` |

> 公网固定入口使用 TLS 终止的 TCP，SSH 需要 `ProxyCommand`，配置见
> [`TAILSCALE-CLIENT.md`](TAILSCALE-CLIENT.md)。只允许 HTTP/HTTPS 的环境
> 请用 HTTPS 作业接口，见 [`HTTPS-API.md`](HTTPS-API.md)。

## 3. 新使用者接入（公钥）

每个使用者生成自己的密钥，**只把 `.pub` 公钥**交给维护者：

```bash
ssh-keygen -t ed25519 -f ~/.ssh/b4-pool-<name> -C b4-pool-<name>
cat ~/.ssh/b4-pool-<name>.pub
```

维护者登记 owner（只能是小写字母/数字/连字符，1–16 字符）：

```powershell
wsl -d Ubuntu-22.04 -u root -- /usr/local/sbin/add-b4pool-client <owner> "ssh-ed25519 AAAA... b4-pool-<name>"
```

客户端 `~/.ssh/config`：

```sshconfig
Host b4-pool
    HostName <LAN_IP>
    Port 22022
    User b4pool
    IdentityFile ~/.ssh/b4-pool-<name>
    IdentitiesOnly yes
    StrictHostKeyChecking accept-new
    ConnectTimeout 8
```

验证：

```bash
ssh b4-pool
# 只应返回池协议输出/错误，不提供 shell
```

### 3.1 用 GitHub 用户名登记

如果使用者已经把 SSH 公钥放在 GitHub（`https://github.com/<user>.keys` 可读），
维护者可以一条命令登记：

```powershell
powershell -ExecutionPolicy Bypass -File .\register-github-client.ps1 -Owner lab-a -GitHubUser <GitHub用户名>
```

脚本会拉取该用户的全部公钥，逐个登记到同一个 owner。

## 4. 客户端使用池

```bash
export B4POOL_KIT=~/.local/share/910b4-pool/kit
b4pool() { python3 "$B4POOL_KIT/pool/b4pool.py" --ssh b4-pool "$@"; }

b4pool status
```

提交一个最小 smoke 作业：

```bash
job="smoke-<owner>-$(date +%s)"
b4pool submit "$job" "$B4POOL_KIT/smoke" --build-sec 60 --npu-sec 60
b4pool job "$job"
mkdir -p "results/$job"
b4pool fetch "$job" "results/$job.tar.gz"
tar -xzf "results/$job.tar.gz" -C "results/$job"
cat "results/$job/artifacts/verified.txt"
```

正式开发把 `src/`、`run_npu.sh`、可选 `build.sh`/`verify.sh` 放进 staging 目录再
`submit`。作业按 owner 隔离；同一 owner 的任务名不要重复。

## 5. 槽位示例

| 槽位 | Notebook 账号 | 物理板号 | 状态 | 到期 |
|---|---|---|---|---|
| `b4-a` | `<account-a>` | `<board-id-a>` | online（10h） | `<timestamp>` |
| `b4-b` | `<account-b>` | `<board-id-b>` | online（2h） | `<timestamp>` |
| `b4-c` | `<account-c>` | `<board-id-c>` | invalid | — |

规则：

- 每个槽位必须探测到真实 `physical_device_id`，否则不注册。
- 同一块物理板不能同时出现在两个槽位；重复时只停止新 Notebook 并重试。
- 2h 槽位在剩余不足 60 分钟时轮换；10h 槽位在剩余不足 90 分钟时轮换。
- 轮换前先 `drain`，等该槽位作业结束，再 stop/create/probe/register/open。

## 6. GitCode API 迁移经验

- 旧地址 `https://gitcode.com/aihub/api/v1/...` 可能返回 404 HTML。
- 新 API 网关是 `https://web-api.gitcode.com`，路径不变。
- 网关可能要求同时发送账号 Cookie、Bearer Token 和浏览器
  `User-Agent` / `Origin` / `Referer`。
- Cookie 文件格式是每行 `NAME=VALUE`（不是 Netscape TSV）。
- Token 刷新端点是 `https://web-api.gitcode.com/uc/api/v1/user/token/refresh`。
- 如果 refresh 返回 `REFRESH_TOKEN_ERROR`，不要反复重试；重新登录并导出完整
  Cookie。旧 Cookie 继续使用浏览器可能被轮换，导出后要立刻验证。

## 7. 维护命令

```powershell
# WSL / 池状态
wsl -d Ubuntu-22.04 -u root -- systemctl status b4pool-coordinator.service --no-pager
wsl -d Ubuntu-22.04 -u root -- journalctl -u b4pool-coordinator.service -n 50 --no-pager

# 重启池服务
wsl -d Ubuntu-22.04 -u root -- systemctl restart b4pool-coordinator.service

# WSL 是否在运行
wsl -l -v

# Windows 转发进程 / 日志
Get-NetTCPConnection -LocalPort 22022 -State Listen
Get-Content "$env:USERPROFILE\.local\share\910b4-pool\proxy.log" -Tail 20
```

- 开机自启脚本由维护者按自己的 Windows 环境编写；不要提交带真实路径的脚本。
- WSL 内的 `systemd` 会在发行版启动时自动拉起 `sshd` 和 `b4pool-coordinator`。
- Notebook 是短租；到期前用 `create_env.py` 重新申请，`probe_notebook.py`
  读板号，`manage_slot.py register/open` 换租。`stop_env.py` 可主动停止。

## 8. 已验证

- 新公钥登记 → SSH → `{"action":"status"}` 返回池状态。
- smoke 作业：queued → build → npu → verify → done；取回产物
  `artifacts/verified.txt`：`PASS: 4096 bytes from device memory`。
- 自动维护：`ops/pool-maintain.ps1 -Mode Check` 返回 `ok=True`，能读取槽位/作业。

## 9. 安全边界

- 每个使用者独立密钥、独立 owner；不要共用私钥。
- `authorized_keys` 使用 `restrict` + forced command，不能开 shell、不能端口转发。
- 池的 Cookie/Token 只放在协调机 `~/.config/b4pool/<env>/accounts/`，权限 600。
- 不要把 `accounts/`、`*.cookies`、`*.oauth`、`*.refresh`、私钥提交到 Git 或发群。
- 合作结束后删除对应公钥行并重启 sshd。
