# B4Pool 一页接入

> 维护者会单独给你三样东西：**API 地址、Owner、Owner Token**。
> Token 是私密凭证，只放在本机 `env.sh` / `env.ps1`，不要提交到 Git、
> 不要发到群聊或 Issue。

## 0. 你需要什么

- Python 3.10+；
- `git`；
- 能访问池的 HTTPS 入口；
- 可选：SSH 客户端和一对 SSH 密钥（需要维护者把你的公钥加入池主机）。

客户端只用 Python 标准库，不需要 `pip install`。

## 1. 下载客户端

```bash
git clone https://github.com/hfutslowpoke/b4pool.git
cd b4pool/client
```

## 2. 配置 Token

### Linux / WSL / macOS

```bash
cp env.example.sh env.sh
nano env.sh
```

把 `env.sh` 改成维护者给你的值：

```bash
export B4POOL_API_URL="https://<POOL_HOST>/pool"
export B4POOL_TOKEN="b4p_..."
export B4POOL_OWNER="<owner>"
export B4POOL_JOB_PREFIX="<job-prefix>"
export B4POOL_CA_FILE=""
export B4POOL_INSECURE="0"
```

然后：

```bash
chmod 600 env.sh
source env.sh
python3 b4pool_http.py whoami
python3 b4pool_http.py status
```

### Windows PowerShell

```powershell
cd b4pool\client
Copy-Item env.example.ps1 env.ps1
notepad env.ps1
. .\env.ps1
python b4pool_http.py whoami
python b4pool_http.py status
```

`whoami` 应返回你的 owner、token_id 和 expires；`status` 返回池槽位和
你未完成的作业。

如果入口使用局域网/企业自签证书，设置：

```bash
export B4POOL_CA_FILE=/path/to/ca.crt
```

只有临时排错才用 `--insecure` 或 `B4POOL_INSECURE=1`，不要长期使用。

## 3. 看板

浏览器打开：

```text
https://<POOL_HOST>/pool/
```

看板是**公开只读**的，不需要 Token，只显示聚合数据：

- 在线槽位、可接单槽位；
- 排队作业、预计等待时间；
- 阶段分布和槽位状态。

它不会显示 owner、真实 job ID、Notebook ID、板号或 Token。
提交作业和下载产物仍然需要 Owner Token。

## 4. 先跑一个 910B4 smoke

仓库自带一个可以直接跑通的最小示例：

```bash
mkdir -p artifacts
cp -a staging-example ../staging-smoke
python3 b4pool_http.py submit smoke-001 ../staging-smoke \
  --build-sec 300 --npu-sec 120
python3 b4pool_http.py job smoke-001
```

轮询 `job` 到 `done`，然后：

```bash
python3 b4pool_http.py fetch smoke-001 artifacts/smoke-001.tar.gz
mkdir -p artifacts/smoke-001
tar -xzf artifacts/smoke-001.tar.gz -C artifacts/smoke-001
cat artifacts/smoke-001/verified.txt
```

期望输出：

```text
PASS: 4096 bytes from device memory
```

确认链路通了，再换成你自己的项目。

## 5. 换成你的项目

`staging/` 是上传到远程 Notebook 的目录，约定：

```text
build.sh          可选；编译
run_npu.sh        必需；在 NPU 上运行
verify.sh         可选；校验输出
```

执行顺序：

```text
upload → build.sh（如有）→ run_npu.sh → verify.sh（如有）→ collect → done
```

脚本在远程 bash 中运行，工作目录是 staging 根目录。产物写到
`$B4_ARTIFACTS`，池会收集这个目录。

`verify.sh` 应该把 `PASS` / `FAIL` 写进：

```text
$B4_ARTIFACTS/verified.txt
```

失败时返回非零。

提交：

```bash
python3 b4pool_http.py submit my-job-001 ./staging \
  --build-sec 600 --npu-sec 900
```

作业 ID 规则：

```text
[a-z0-9][a-z0-9-]{0,63}
```

同一个 ID 不要提交两次不同源码。

## 6. 产物

`fetch` 下载的 `artifacts.tar.gz` 通常包含：

```text
artifacts/stages/build/run.log
artifacts/stages/npu/run.log
artifacts/stages/verify/run.log
artifacts/verified.txt
artifacts/*.bin / *.txt
```

先看 `verified.txt` 和三个 `run.log`，再决定改代码还是重跑。

## 7. SSH（可选）

维护者把你的公钥加入池主机的 `authorized_keys` 后，可以走 SSH
强制命令入口。它**没有交互 shell**，只能执行池的 `status` / `submit` /
`job` / `fetch` 协议。

`~/.ssh/config`：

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

测试：

```bash
ssh -T b4-pool
```

SSH 客户端脚本在仓库 `kit/pool/b4pool.py`，只用 Python 标准库：

```bash
python3 ../kit/pool/b4pool.py --ssh b4-pool status
python3 ../kit/pool/b4pool.py --ssh b4-pool job smoke-001
python3 ../kit/pool/b4pool.py --ssh b4-pool fetch smoke-001 artifacts/smoke-001.tar.gz
```

SSH 和 HTTPS API 共用同一个队列和产物目录，选一个入口即可。

## 8. 限制

- 压缩包 ≤64 MiB，解压后 ≤256 MiB；
- `build_s`、`npu_s` 各自有上限，具体以 API 返回为准；
- 当前没有 cancel 端点：作业需要等它到终态，或换新 job ID 重跑；
- 一个 owner 建议同时只压 1 个作业；
- Notebook 到期/换板时作业可能 `lost`，换新 ID 重跑；
- 每个 Token 有请求速率限制；
- 公开看板是匿名只读，但作业和产物按 Owner 隔离。

## 9. 常见错误

| 现象 | 处理 |
|---|---|
| 401 invalid token | Token 过期/吊销/拼错；找维护者换新 Token |
| 403 | 代理/WAF/网关拦截；确认用 HTTPS 443 |
| 404 no such job | 作业 ID 不属于你的 owner |
| 409 job ID already used | 同一 ID 提了不同源码；换新 ID |
| 409 artifacts not ready | 作业还没到终态；继续轮询 `job` |
| 413 | 包太大；压缩到 ≤64 MiB |
| 429 | 请求太快；降低轮询频率 |
| 连接超时 | 本机网络/代理；确认池入口可达 |

## 10. 安全

- Token 只放在本机 `env.sh` / `env.ps1`，权限设为 `600`；
- 不要把 Token、Cookie、私钥、作业产物提交到 Git；
- 不要把 Token 发到 Issue、群聊或公开文档；
- Token 过期或被泄露时，联系维护者吊销并重新签发；
- 维护者不会向你索要 GitCode Cookie 或密码。

## 11. 需要帮助时提供什么

只提供这些非敏感信息：

```text
owner:
token_id:        # whoami 返回的 token_id，不是 Token
job:
phase:
错误信息:
```

不要发送 Token 本身、Cookie、SSH 私钥或完整环境文件。
