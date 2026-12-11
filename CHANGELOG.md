# Changelog

## 2026-12-11 — onboarding and personal renewal fixes

### Added

- `client/ONBOARDING.md`：一页接入文档，覆盖 Token 配置、看板、smoke、staging、
  SSH、限制和排错。

### Fixed

- B 路续租兼容 GitCode 返回的 `Z` 结尾 ISO 时间（Python 3.10）。
- `register_online.py` 从 `B4_PERSONAL_STAGE/notebooks` 读取新 descriptor。
- `renew_personal.sh` 从 `kit/personal/` 解析 Playwright，避免从仓库根目录运行时
  找不到 `node_modules`。
- 跳过已停止的同账号槽位，不再要求为它们补临时板号。

## 2026-12-10 — public dashboard and open-source packaging

### Added

- `ui/`：零依赖看板，展示槽位、队列、阶段分布、下一作业/队列清空 ETA、运行中 NPU。
- `api/public_status.py`：`GET /v1/public/status` 聚合状态，不含 owner/job/notebook/板号/凭证。
- `api/b4pool_api.py`：静态看板服务（`/`、`/pool/`、`/ui/*`）；公开状态按 IP 限速。
- `ui/dev_server.py`：无 API 的本地预览；自动回退到演示数据。
- `tests/test_public_status.py`、`tests/test_api_public.py`：隐私、ETA、路由、鉴权测试。
- `AGENTS.md`、`CONTRIBUTING.md`、`SECURITY.md`、`CODE_OF_CONDUCT.md`、`LICENSE`、`docs/ARCHITECTURE.md`。
- 脱敏后的 `docs/EXAMPLE-DEPLOYMENT.md`、`docs/GITHUB-ACCESS.md`。
- `kit/personal/`：B 路 personal `/online-action/` 单槽续租、批量到期检查、
  只读诊断、descriptor 手工转换。
- `ops/personal-renew.ps1`：B 路续租的 Windows 入口（默认 dry-run）。
- `ops/wsl/add_online_slot.py`、`job_probe.py`、`probe_slots.py`：注册与只读诊断。
- `tests/test_personal_renew.py`：B 路到期筛选测试。
- `deploy/systemd/b4pool-personal-renew.service/.timer`：可选 B 路定时检查。
- `deploy/Caddyfile.example`、`deploy/nginx-pool.conf.example`：TLS 反代示例。
- `docs/NETWORK.md`：Tailscale/Caddy/Nginx/Cloudflare/局域网/SSH 入口对照。
- `docs/NETWORK-RUNBOOK.md`：逐方案安装、DNS、防火墙、验收、排错。
- `deploy/network/`：局域网证书生成、入口验收、Cloudflare/SSH 示例。

### Changed

- 根 `README.md` 改为独立开源项目说明。
- 部署文档增加 `ui/` 拷贝和 `B4POOL_UI_DIR`。
- 公开状态使用稳定哈希作业引用；公开看板不显示 owner、真实 job ID、notebook_id、板号。
- 统一配置目录为 `~/.config/b4pool/default/`，服务名为 `b4pool-coordinator`。
- 移除历史领域语境，只保留维护者与使用者文档。
- 看板演示数据使用通用槽位名（`b4-a`…`b4-n`），不包含真实账号或板号。
- 7 个账号逐个完成 create → probe → build → npu → verify → collect → stop，
  7/7 返回 `PASS: 4096 bytes from device memory`。
- `b4pool_api.py` 新增 `--tls-cert` / `--tls-key`，可以不经反向代理直接 HTTPS。
- 入口文档从“必须 Tailscale”改为“任选 TLS 入口”；Tailscale 仍保留为示例。
- `renew_due.py` 默认只读；必须 `--apply`（Windows 为 `-Apply`）才会替换
  live personal Notebook。
- `client/b4pool_http.py` 支持 `B4POOL_CA_FILE` / `B4POOL_INSECURE`，
  局域网自签环境不用每次手写 `--ca-file`。
- `client/staging-example/` 补齐 `smoke.cpp`，成为可直接提交跑通的 910B4 示例。
- 删除重复的 API 客户端副本，客户端统一到 `client/b4pool_http.py`。
- 删除未使用的旧 staging 模板目录，避免指向不存在的示例源码。
- `kit/lock-validation.json` 去掉旧领域标识块；`test_pool.py` 改用通用 job ID。
- `AGENTS.md` 修正 `pool_info.py` 路径为 `ops/wsl/pool_info.py`。

## 2026-12-01 — b4pool/pool-kit

### Added

- `docs/DEPLOY-FROM-SCRATCH.md`：从空 WSL + GitCode 账号建池。
- `docs/MAINTAINER.md` / `docs/USER.md` / `docs/OPERATIONS.md` / `docs/SECURITY.md`。
- `kit/`：create/stop/probe/refresh、coordinator、worker、槽位管理、smoke。
- `api/`：HTTPS 作业 API + 客户端。
- `deploy/`：systemd 单元示例、refresh-all 脚本。
- `client/`：Owner Token 接入、env 模板、staging 示例。
- `ops/`：30 分钟轮换/续租/加卡自动维护。

### Verified

- `ops/pool-maintain.ps1 -Mode Check`：`ok=True`，能读取槽位/作业。
- `client/b4pool_http.py whoami/status`：需要真实 Owner Token（仓库不含）。
- `kit/pool/setup-coordinator.sh`：能生成 `pool.json` 和 venv。
- `create_env.py` / `probe_notebook.py` / `manage_slot.py`：已在 2026-12-01
  的实际部署中跑通（见 `docs/EXAMPLE-DEPLOYMENT.md`）。

### Known limitations

- 平台可能把新 Notebook 分到其他槽位已占用的物理板；`rotate_slot.py` 会拒绝并重试。
- 同一账号不一定能创建第二台 Notebook；`add_card.py` 会跳过已有 Notebook。
- GitCode refresh token 可能服务端失效（`REFRESH_TOKEN_ERROR`）；需要重新登录导出。
- 自动维护任务只在 Windows 用户登录时运行；WSL/OpenCode 服务需要可用。

### Excluded

- `.cookies`、`.oauth`、`.refresh`、真实 `token.txt`、`env.ps1`/`env.sh`、
  `api-tokens.json`、私钥、构建产物、运行日志。
- 本地会话工作区、使用者作业实现。
