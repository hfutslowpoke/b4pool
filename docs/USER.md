# 使用者指南

> 你只需要一个 Owner Token、Python 3.10+ 和一个 `staging/` 目录。
> 客户端只用标准库，不需要 `pip install`。
> 池的维护由维护者负责；本文只讲怎么用。

## 1. 拿到什么

维护者会给你：

```text
API 地址：https://<your-pool-host>/pool
Owner：   <owner>
Token：    b4p_...
```

可能还会给 SSH 入口和公钥配置，见 [`POOL-ACCESS.md`](POOL-ACCESS.md)。

## 2. 配置客户端

```bash
# WSL / Linux
cp client/env.example.sh client/env.sh
nano client/env.sh
source client/env.sh
python3 client/b4pool_http.py whoami
python3 client/b4pool_http.py status
```

```powershell
# Windows PowerShell
Copy-Item client\env.example.ps1 client\env.ps1
notepad client\env.ps1
. .\client\env.ps1
python client\b4pool_http.py whoami
python client\b4pool_http.py status
```

`whoami` 应返回你的 owner、token_id、expires。
`status` 返回池槽位和你未完成的作业。

## 3. 准备 staging

池只要求：

- `run_npu.sh`：必需；
- `build.sh`：可选；
- `verify.sh`：可选。

执行顺序：

```text
upload → build.sh → run_npu.sh → verify.sh → collect → done
```

脚本在远程 bash 中运行，工作目录是 staging 根目录。
产物写到 `$B4_ARTIFACTS`；`verify.sh` 应把 PASS/FAIL 写进
`$B4_ARTIFACTS/verified.txt`。

最小可运行示例：

```bash
cp -a client/staging-example ./staging
```

它自带 `smoke.cpp`，原样提交会跑一个真实 910B4 smoke，返回
`PASS: 4096 bytes from device memory`。确认链路通后，再按你的项目修改
`build.sh`/`run_npu.sh`/`verify.sh`。

## 4. 提交和查看

```bash
python3 client/b4pool_http.py submit my-job-001 ./staging \
  --build-sec 600 --npu-sec 900

python3 client/b4pool_http.py job my-job-001
python3 client/b4pool_http.py fetch my-job-001 artifacts/my-job-001.tar.gz
```

作业 ID 规则：`[a-z0-9][a-z0-9-]{0,63}`。
同一个 ID 不要提交两次不同源码；失败/完成后换新 ID。

产物通常包含：

```text
artifacts/stages/build/run.log
artifacts/stages/npu/run.log
artifacts/stages/verify/run.log
artifacts/verified.txt
```

先看 `verified.txt`，再看三个 `run.log`。

## 5. 限制

- 压缩 ≤64 MiB，解压 ≤256 MiB。
- `build_s`、`npu_s` ≤3600。
- 一个 owner 同时只压 1 个作业（建议）。
- 当前没有 `cancel` 接口；排队/运行中的作业需要等它结束，或换新 job id 重跑。
- 槽位轮换时作业可能 `lost`；换新 job id 重跑。
- 不提交 Token/Cookie；不要把别人的产物写到你的目录。

## 6. SSH（可选）

如果维护者给了入口：

```sshconfig
Host b4-pool
    HostName <your-pool-host>
    Port 8443
    User b4pool
    IdentityFile ~/.ssh/b4-pool-<owner>
    IdentitiesOnly yes
    StrictHostKeyChecking accept-new
    ProxyCommand openssl s_client -quiet -connect %h:%p -servername %h
```

SSH 客户端脚本在仓库 `kit/pool/b4pool.py`，只用 Python 标准库：

```bash
python3 kit/pool/b4pool.py --ssh b4-pool status
python3 kit/pool/b4pool.py --ssh b4-pool submit my-job ./staging
python3 kit/pool/b4pool.py --ssh b4-pool fetch my-job artifacts/my-job.tar.gz
```

具体见 [`POOL-ACCESS.md`](POOL-ACCESS.md)。入口可以是 Tailscale、Caddy、
Cloudflare Tunnel 或局域网，见 [`NETWORK.md`](NETWORK.md)。

## 7. 排错

| 现象 | 先做什么 |
|---|---|
| 401 invalid token | 检查 `env.sh`/`env.ps1` 是否有 `\r`；Token 是否过期 |
| 404 no such job | 作业 ID 是否属于你的 owner |
| 409 job ID already used | 换新 ID |
| 413 | 包太大 |
| `failed` | 看 `artifacts/stages/*/run.log` |
| `lost` | 槽位轮换/Notebook 换板；换新 job id |
| SSH 连不上 | 优先用 HTTPS API |

完整表见 [`TROUBLESHOOTING.md`](TROUBLESHOOTING.md)。
