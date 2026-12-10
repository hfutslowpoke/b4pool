# 池使用者接入

> 你只需要一个 Owner Token、Python 3.10+ 和这个目录。客户端只用标准库，
> 不需要 `pip install`。只想快速接入看
> [`ONBOARDING.md`](ONBOARDING.md)；池的部署/维护在
> [`../docs/MAINTAINER.md`](../docs/MAINTAINER.md)。

## 1. 拿到什么

维护者会给你：

```text
API 地址：https://<your-pool-host>/pool
Owner：   <your-owner>
Token：    b4p_...
```

Token 只属于你的 owner；作业、产物、日志都按 owner 隔离。

## 2. 配置

```powershell
# Windows PowerShell
Copy-Item env.example.ps1 env.ps1
notepad env.ps1       # 填 B4POOL_API_URL / B4POOL_TOKEN / B4POOL_OWNER
. .\env.ps1
python b4pool_http.py whoami
python b4pool_http.py status
```

```bash
# WSL / Linux
cp env.example.sh env.sh
nano env.sh
source env.sh
python3 b4pool_http.py whoami
python3 b4pool_http.py status
```

局域网/企业自签证书：在 `env.sh` 里设置 `B4POOL_CA_FILE=/path/to/ca.crt`，
或每次加 `--ca-file /path/to/ca.crt`。临时测试才用 `--insecure` /
`B4POOL_INSECURE=1`。

`whoami` 应返回你的 owner、token_id、expires。

## 3. 提交作业

`staging/` 是你要上传的目录。约定：

- `run_npu.sh`：必需，在 NPU 上运行；
- `build.sh`：可选，先编译；
- `verify.sh`：可选，校验输出并把 PASS/FAIL 写进 `$B4_ARTIFACTS`。

池会按：

```text
upload → build.sh（如有）→ run_npu.sh → verify.sh（如有）→ collect → done
```

执行，并收集 `$B4_ARTIFACTS` 下的产物。

```powershell
python b4pool_http.py submit my-job-001 .\staging --build-sec 600 --npu-sec 900
python b4pool_http.py job my-job-001
python b4pool_http.py fetch my-job-001 artifacts\my-job-001.tar.gz
```

作业 ID 规则：`[a-z0-9][a-z0-9-]{0,63}`；同一个 ID 不要提交两次不同源码。

`client/staging-example/` 是一个**可以直接跑通**的最小 910B4 示例：

```text
build.sh         用 g++ 编译 smoke.cpp
run_npu.sh       在 NPU 上运行
verify.sh        校验并写 verified.txt
activate-cann.sh 激活 CANN
smoke.cpp        最小 AscendCL 程序
```

先原样提交一次，确认远端返回 `PASS: 4096 bytes from device memory`，再把
`smoke.cpp`/脚本换成你的项目。也可以改成 CMake 或 Python，只要遵守三段式即可。

## 4. 产物

`fetch` 下载的 `artifacts.tar.gz` 通常包含：

```text
artifacts/stages/build/run.log
artifacts/stages/npu/run.log
artifacts/stages/verify/run.log
artifacts/verified.txt
artifacts/*.bin / *.txt
```

先看 `verified.txt` 和三个 `run.log`，再决定改代码还是重跑。

## 5. SSH（可选）

如果维护者给了你 SSH 公钥入口：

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

具体见 [`../docs/POOL-ACCESS.md`](../docs/POOL-ACCESS.md)。入口不绑定
Tailscale，可选 Caddy、Cloudflare Tunnel、Nginx 或局域网，见
[`../docs/NETWORK.md`](../docs/NETWORK.md)。

## 6. 限制

- 压缩 ≤64 MiB，解压 ≤256 MiB。
- `build_s`、`npu_s` ≤3600。
- 一个 owner 同时只压 1 个作业（建议）。
- 槽位轮换时作业可能 `lost`；换新 job id 重跑。
- 不提交 Token/Cookie；不要把别人的产物写到你的目录。
