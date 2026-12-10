# B4Pool · 910B4 共享算力池

> 把多台 GitCode 910B4 Notebook 组织成一个可排队、可维护、可观测的共享资源池。
> 自带 HTTPS 作业 API、Owner 隔离、零依赖看板和给 AI agent 的维护手册。
>
> 本目录是**独立仓库**：没有 submodule，不引用其他仓库。
> GitHub：<https://github.com/hfutslowpoke/b4pool>

![B4Pool dashboard](docs/assets/dashboard.jpg)

## 1. 它解决什么问题

- **多账号多 Notebook**：每个 GitCode 账号可以有自己的长租/短租 Notebook，池统一调度。
- **不重复用板**：创建后读取真实 `physical_device_id`，同一块 910B4 不会同时注册到两个槽位。
- **作业队列**：`queued → upload → build → npu → verify → collect → done`，按 owner 隔离。
- **租约安全**：剩余 15 分钟保护窗口；轮换前先 `drain`，不强制停止正在跑的 NPU 作业。
- **公开可观测**：看板展示槽位、队列、阶段分布和 ETA，不暴露 owner、job ID、板号或凭证。
- **Agent 可维护**：`AGENTS.md`、`ops/`、`docs/MAINTAINER.md` 把维护规则写成可执行步骤。

## 2. 组成

文档按角色组织：维护者见 [`docs/README.md`](docs/README.md)，使用者先看
[`client/ONBOARDING.md`](client/ONBOARDING.md) 一页接入，再看
[`docs/USER.md`](docs/USER.md)。路由、上传、执行和结果返回的细节见
[`docs/HOW-IT-WORKS.md`](docs/HOW-IT-WORKS.md)；入口不绑定 Tailscale，
可选方案见 [`docs/NETWORK.md`](docs/NETWORK.md)，完整配置 runbook 见
[`docs/NETWORK-RUNBOOK.md`](docs/NETWORK-RUNBOOK.md)。

```text
使用者（HTTPS /pool 或 SSH）
        │
        ▼
b4pool_api.py  ──  Owner Token、提交/查询/下载、公开看板/状态
        │
        ▼
b4pool.py serve（coordinator）
        │  选槽、排队、阶段推进、产物收集
        ▼
GitCode Jupyter Notebook（Ascend 910B4）
        ▲
        │  create_env.py / probe_notebook.py / b4ctl.py
        └─ GitCode 账号（cookies + oauth + refresh，仅维护者本机）
```

| 组件 | 路径 | 说明 |
|---|---|---|
| Notebook 管理 | `kit/` | 创建/停止/探板/刷新 Token/Jupyter 客户端 |
| Coordinator | `kit/pool/` | 槽位、队列、worker、槽位管理 |
| B 路续租 | `kit/personal/` | personal `/online-action/` 槽位续租与批量检查 |
| HTTPS API | `api/` | Owner Token、作业提交/查询/产物、公开状态 |
| 看板 | `ui/` | 零依赖 HTML/CSS/JS；可单独部署 |
| 客户端 | `client/` | 环境变量模板、staging 示例、HTTP 客户端 |
| 部署 | `deploy/` | systemd 单元、Caddy/Nginx 示例、刷新脚本 |
| 自动维护 | `ops/` | 30 分钟唤醒、轮换、续租、加卡、诊断 |
| 文档 | `docs/` | 从零建池、维护、接入、网络、安全、排错 |

## 3. 快速开始

### 3.1 只看 UI（无需池）

```bash
python3 ui/dev_server.py --port 8787
# 打开 http://127.0.0.1:8787/
```

没有 API 时看板会显示内置演示数据，并明确标注“演示模式”。

### 3.2 跑测试

```bash
python3 -m unittest discover -s tests -v
```

测试覆盖公开状态脱敏、ETA、空数据、无槽位、`/` 与 `/pool/` 看板路由、
静态资源、Owner API 需要 Token、B 路 `renew_due.py` 的到期筛选，以及客户端
CA/HTTPS 校验。`kit/pool/test_pool.py` 依赖 `fcntl`，请在 WSL/Linux 的池
环境里运行。

### 3.3 建一个池

按 [`docs/DEPLOY-FROM-SCRATCH.md`](docs/DEPLOY-FROM-SCRATCH.md) 从空 WSL/Linux
主机开始：

1. 创建池用户与目录；
2. 导入 GitCode 账号（Cookie/OAuth 只留在池主机）；
3. `create_env.py` 创建第一台 Notebook；
4. `probe_notebook.py` 读真实板号；
5. `manage_slot.py register/open` 注册槽位；
6. 启动 `b4pool-coordinator`、`b4pool-api`、`b4pool-refresh.timer`；
7. 用 `ops/install-wake-task.ps1` 安装自动维护（Windows）。

### 3.4 接入已有池

```bash
cp client/env.example.sh client/env.sh
# 填 B4POOL_API_URL / B4POOL_TOKEN / B4POOL_OWNER
source client/env.sh
python3 client/b4pool_http.py whoami
python3 client/b4pool_http.py status
python3 client/b4pool_http.py submit my-job-001 ./staging --build-sec 600 --npu-sec 900
python3 client/b4pool_http.py job my-job-001
python3 client/b4pool_http.py fetch my-job-001 artifacts/my-job-001.tar.gz
```

`staging/` 必须包含 `run_npu.sh`；`build.sh`、`verify.sh` 可选。
[`client/staging-example/`](client/staging-example/) 是一个自带 `smoke.cpp`、
可以直接提交跑通的最小 910B4 示例。

## 4. 看板

启动 API 后打开：

```text
http://127.0.0.1:8790/                  本机
https://<POOL_HOST>/pool/               经任意 HTTPS 入口
```

入口可以是 Tailscale、Cloudflare Tunnel、Caddy、Nginx 或局域网自签证书，
见 [`docs/NETWORK.md`](docs/NETWORK.md)。看板不需要 Tailscale 客户端。

看板展示：

- 在线槽位 / 总槽位、可接新作业的槽位；
- 每个槽位的状态、租约剩余、NPU 是否忙、待跑队列；
- 排队作业（哈希引用）、阶段、等待时间、NPU 预算；
- 预计下一作业开始时间、队列清空时间、阶段分布；
- 数据过期提示和演示模式提示。

公开状态接口：

```http
GET /v1/public/status
```

只返回聚合数据。**不包含** owner、真实 job ID、notebook_id、物理板号、
Cookie、OAuth、Owner Token 或产物。作业引用是稳定哈希。默认 120 请求/分钟/IP。

详见 [`ui/README.md`](ui/README.md)、[`docs/HTTPS-API.md`](docs/HTTPS-API.md)。

## 5. 给 Agent 维护者

把 [`AGENTS.md`](AGENTS.md) 作为入口。它规定了硬性边界：

- 不读取、复制、提交 `accounts/`、`*.cookies`、`*.oauth`、`*.refresh`、
  `api-tokens.json`、私钥；
- 有 active job 时先 `drain` 并等待，绝不强停；
- 轮换前查 `jobs.sqlite` / `ops/state`；
- 重复物理板只停止新 Notebook，不碰健康槽位；
- 单次最多轮换 2 个槽位，做不完留到下一轮；
- 不向外部平台重复提交，不 push 使用者分支。

维护命令、状态来源和故障处理见 [`docs/MAINTAINER.md`](docs/MAINTAINER.md)、
[`docs/OPERATIONS.md`](docs/OPERATIONS.md)、[`ops/README.md`](ops/README.md)。

## 6. 安全与隐私

- 这个仓库**不包含**任何真实 Cookie、OAuth、Owner Token、账号文件、私钥、
  运行日志、产物或物理板号。
- 池主机的凭证放在 `~/.config/b4pool/<env>/accounts/`，权限 600；不要提交。
- 公开看板走聚合接口；Owner 作业仍通过 Bearer Token 隔离。
- 部署前建议跑一遍：

```bash
git grep -n -E "b4p_[A-Za-z0-9_-]{20,}|GITCODE_(ACCESS|REFRESH)_TOKEN=|HWWAFSESID=|BEGIN .*PRIVATE KEY" -- '*.py' '*.json' '*.sh' '*.ps1' '*.js' '*.cjs'
```

详见 [`docs/SECURITY.md`](docs/SECURITY.md) 和
[`docs/RELEASE-CHECKLIST.md`](docs/RELEASE-CHECKLIST.md)。

## 7. 目录

```text
b4pool/
├── README.md
├── AGENTS.md                 Agent 维护者入口与硬性边界
├── opencode.json             pool-ops agent 的权限边界
├── CONTRIBUTING.md
├── SECURITY.md
├── LICENSE
├── docs/
│   ├── README.md             按角色的文档索引
│   ├── DEPLOY-FROM-SCRATCH.md
│   ├── HOW-IT-WORKS.md
│   ├── MAINTAINER.md
│   ├── USER.md
│   ├── OPERATIONS.md
│   ├── SECURITY.md
│   ├── NETWORK.md
│   ├── NETWORK-RUNBOOK.md
│   ├── HTTPS-API.md
│   ├── POOL-ACCESS.md
│   ├── TROUBLESHOOTING.md
│   ├── TAILSCALE-CLIENT.md
│   ├── TAILSCALE-RECOVERY.md
│   ├── GITHUB-ACCESS.md
│   ├── RELEASE-CHECKLIST.md
│   ├── VALIDATION.md
│   └── EXAMPLE-DEPLOYMENT.md
├── kit/                      create/stop/probe/refresh/Jupyter + coordinator
│   └── personal/             B 路 personal 续租（可选）
├── api/                      HTTPS API + 公开状态
├── ui/                       零依赖看板 + 预览服务器
├── client/                   使用者接入模板 + 可运行 staging 示例
├── deploy/                   systemd / Caddy / Nginx / refresh 示例
│   └── network/              证书生成、入口验收、Cloudflare/SSH 示例
├── ci/                       GitHub Actions 示例（复制到 .github/workflows 启用）
├── ops/                      自动维护/唤醒/诊断
└── tests/                    公开状态 API 与看板服务测试
```

## 8. 当前状态

- 已验证：7 个账号逐个 create → probe → build → npu → verify → collect →
  stop，7/7 返回 `PASS: 4096 bytes from device memory`。
- 已验证：槽位轮换、重复板拒绝、Owner 隔离、HTTPS 提交/下载、公开状态脱敏、
  看板 `/` 与 `/pool/` 路由、ETA 估算、演示模式。
- B 路 personal 续租工具已纳入 `kit/personal/`，包含单槽续租、批量到期检查、
  只读诊断和可选 systemd timer；本轮只做静态/干跑检查，未替换生产 personal 租约。
- 入口不绑定 Tailscale：API 可接任意 HTTPS 反代，也支持 `--tls-cert/--tls-key`
  直接 TLS。逐方案安装、DNS、防火墙和验收见
  [`docs/NETWORK-RUNBOOK.md`](docs/NETWORK-RUNBOOK.md)。
- `deploy/network/` 提供局域网证书生成、入口验收、Cloudflare/SSH 示例。
- 详见 [`docs/VALIDATION.md`](docs/VALIDATION.md)。
- 已知限制：GitCode API/Cookie 会过期；平台可能连续分配重复板；Windows
  计划任务需要用户登录；自动维护不是“无限加卡”，容量受平台限制。
- 路线图：历史趋势图、队列等待时间分布、维护事件时间线、只读维护者 Token。

## 9. GitHub

已发布为 public 仓库：

```text
https://github.com/hfutslowpoke/b4pool
```

日常更新：

```bash
git add -A
git commit -m "describe your change"
git push
```

如果你想另建一个镜像/分支仓库：

```bash
gh repo create <GITHUB_OWNER>/b4pool --public --source=. --remote=mirror --push
```

发布前按 [`docs/RELEASE-CHECKLIST.md`](docs/RELEASE-CHECKLIST.md) 再检查一次
凭证、日志和截图。

## 10. License

MIT。见 [`LICENSE`](LICENSE)。第三方内容/依赖遵循各自许可证。
