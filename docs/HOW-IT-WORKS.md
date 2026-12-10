# 它是怎么跑起来的

本文按一次真实作业的路径解释：请求怎么路由、文件怎么上传、任务怎么执行、
结果怎么返回。代码位置都写在每节末尾。

## 1. 三个入口，同一个队列

```text
HTTPS 客户端 ──► api/b4pool_api.py ──┐
                                     ├──► jobs.sqlite ──► coordinator ──► Notebook
SSH 客户端   ──► b4pool.py request ──┘
                                     │
看板/公开状态 ─► /v1/public/status ───┘（只读快照）
```

- **HTTPS API**：`POST /v1/jobs/{job}` 提交，`GET /v1/jobs/{job}` 查询，
  `GET /v1/jobs/{job}/artifacts` 取产物。Owner Token 绑定 owner。
- **SSH API**：`authorized_keys` 里是 forced command，只能执行
  `b4pool.py request <owner>`，不提供 shell。
- **Coordinator**：`kit/pool/b4pool.py serve` 常驻，读写 `jobs.sqlite`，
  调用 `worker.py` 推进阶段。
- **看板**：`/` 和 `/pool/` 是静态 UI；`/v1/public/status` 是聚合快照。

两条入口共用同一个 `jobs.sqlite` 和产物目录，所以从 HTTPS 提交、从 SSH
查询也是同一个作业。

代码：`api/b4pool_api.py`、`kit/pool/b4pool.py`、`kit/pool/worker.py`。

## 2. 路由：一个作业怎么落到某个槽位

槽位来自 `pool.json.slots`，每个槽位指向一个 Notebook 描述 JSON：

```json
{
  "env": "~/.config/b4pool/default/notebooks/slot-a.json",
  "account": "account-a",
  "drain": false
}
```

描述文件必须包含真实 `physical_device_id`。`worker.slots_from()` 会：

1. 校验 account、notebook_id、base_url、created_at、TTL；
2. 拒绝重复 `physical_device_id`；
3. 同一账号多个槽位时，只让板号已确认的槽位可用；
4. 租约过期、描述损坏或冲突的槽位标记为 invalid。

调度时 `worker.choose_slot()` 对每个候选槽位计算：

```text
eta = max(build_s + TRANSFER, npu_backlog) + npu_s
可接条件：now + eta + GUARD < slot.expires
```

- `GUARD = 15 分钟`：不给“跑到一半租约到期”的槽位派新作业；
- `BUILD_WINDOW = 2`：同一槽位最多两个上游（upload/build/ready）作业；
- `draining` 槽位不接新作业；
- 作业按“任务族压力 + 提交时间”排序，避免同一前缀占满队列；
- NPU 阶段每个槽位同时只 grant 一个作业。

作业阶段：

```text
queued → upload → build（可选）→ ready → npu → verify（可选）
       → collect → done
```

租约快到期时，`grant_npu()` 会把还没开始的作业重新放回 `queued`，
不会强停正在跑的 NPU 作业。

代码：`kit/pool/worker.py` 的 `slots_from`、`choose_slot`、`allocate`、
`grant_npu`、`remote_step`。

## 3. 文件上传：staging 怎么到 Notebook

客户端：

```text
staging/
├── run_npu.sh          # 必须
├── build.sh            # 可选
├── verify.sh           # 可选
└── src/ ...
```

`client/b4pool_http.py` 的 `pack()`：

- 校验路径，拒绝 `.git`、`.ssh`、`accounts`、`.env`、`*.cookies`、
  `*.oauth`、`*.refresh`、`*.pem`、`*.key`；
- 打成 `tar.gz`，压缩 ≤64 MiB，解压 ≤256 MiB；
- 计算 SHA-256，随请求头发送。

HTTPS API：

1. `_read_body()` 读取 body，限制大小；
2. 校验 `X-Content-SHA256`；
3. `core.add_job()` 解包到：
   `state_dir/jobs/<owner>/<job>/payload/`
4. 在 `jobs.sqlite` 写入一行，phase=`queued`。

Coordinator 的 `remote_step()` 在 `upload` 阶段调用
`b4ctl.upload()`：

1. 把 payload 再打成一个带 SHA-256 的 `bundle.tar.gz`；
2. 通过 Jupyter Contents API 写入：
   `PUT /api/contents/<remote-folder>/bundle.tar.gz`，内容是 base64；
3. 在 Notebook kernel 里执行 Python，校验 SHA-256 后解包；
4. 写 `upload.ok`，避免重复上传。

为什么走 Jupyter Contents API：Notebook 只暴露 HTTPS/WSS，没有 SFTP/rsync；
Contents API 是唯一稳定的文件读写通道。base64 会带来约 33% 体积膨胀，所以
压缩包上限是 64 MiB。

代码：`client/b4pool_http.py` 的 `pack`、`api/b4pool_api.py` 的 `_post`、
`kit/pool/b4pool.py` 的 `add_job`/`unpack`、`kit/b4ctl.py` 的 `upload`。

## 4. 远程执行：build、NPU、verify

`b4ctl.start()` 在 Notebook kernel 里执行：

```python
subprocess.run([sys.executable, "remote_job.py", "start", stage], check=True)
```

`remote_job.py` 做三件事：

1. 把阶段状态写到 `artifacts/stages/<stage>/state.json`；
2. 用 `subprocess.Popen(..., start_new_session=True)` 启动独立进程，
   这样 kernel 断开也不影响阶段运行；
3. 运行对应脚本：
   - `build` → `build.sh`
   - `npu` → `npu_lock.sh` + `run_npu.sh`（同一 Notebook 共用 NPU 锁）
   - `verify` → `verify.sh`

`remote_job.py` 会设置：

```text
B4_ARTIFACTS=<remote-folder>/artifacts
```

`run_npu.sh`/`verify.sh` 把结果写到 `$B4_ARTIFACTS`。B 路 personal
Notebook 会先 source `/usr/local/Ascend/cann-9.2.1/set_env.sh`，A 路
notebookcann 会先 source `/opt/conda/Ascend/cann-9.0.0/set_env.sh`。

`b4ctl.wait()` 每 3 秒读一次 `state.json`，直到 `done`/`failed`。

代码：`kit/b4ctl.py` 的 `start`/`status`/`wait`、`kit/remote_job.py`。

## 5. 结果返回：artifacts 怎么回到本地

远程阶段把产物写到：

```text
<remote-folder>/artifacts/
├── stages/build/run.log
├── stages/npu/run.log
├── stages/verify/run.log
├── verified.txt
└── *.bin / *.txt
```

Coordinator 的 `collect` 阶段：

1. `b4ctl.collect()` 递归读取 Jupyter Contents API；
2. 文件内容按 base64 解码，写到本地 `jobs/<owner>/<job>/artifacts/`；
3. worker 打包成 `artifacts.tar.gz`；
4. API `GET /v1/jobs/{job}/artifacts` 以 `application/gzip` 流式返回；
5. 客户端 `fetch` 保存为文件，用户解压查看 `verified.txt`。

```bash
python3 client/b4pool_http.py fetch my-job-001 artifacts/my-job-001.tar.gz
tar -xzf artifacts/my-job-001.tar.gz -C artifacts/my-job-001
cat artifacts/my-job-001/artifacts/verified.txt
```

代码：`kit/b4ctl.py` 的 `collect`、`kit/pool/worker.py` 的 `remote_step`、
`api/b4pool_api.py` 的 artifacts 分支。

## 6. 看板的路由

看板不直接读数据库，也不接触 Token。它只请求：

```http
GET /v1/public/status
```

部署时任意 TLS 入口（Tailscale Funnel、Caddy、Nginx、Cloudflare Tunnel 或
局域网证书）把：

```text
https://<POOL_HOST>/pool/  →  127.0.0.1:8790/
```

API 的 `_target()` 会去掉 `/pool` 前缀；静态文件从 `ui/` 提供。
入口选择见 [`NETWORK.md`](NETWORK.md)，不是必须用 Tailscale。
`/v1/public/status` 返回 `api/public_status.py` 生成的聚合数据：

- 槽位状态、租约、NPU 忙闲、backlog；
- 排队作业的哈希引用、阶段、等待/预计开始/预计完成；
- 不包含 owner、真实 job ID、notebook_id、物理板号、Cookie、Token。

## 7. 一句话总结

```text
客户端打包 staging
  → HTTPS/SSH 进入 API/forced command
  → jobs.sqlite 排队
  → coordinator 按租约/backlog/压力选槽
  → Jupyter Contents API 上传
  → remote_job 在 Notebook 跑 build/npu/verify
  → Contents API 收集 artifacts
  → API 流式下载 tar.gz
```
