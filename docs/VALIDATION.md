# 验证记录

## 2026-12-10 — 7 个账号的完整 smoke

在不注册生产槽位的前提下，对 7 个 GitCode 账号逐个执行：

```text
create_env.py（2h 测试 Notebook）
  → probe_notebook.py（真实 910B4 + 板号）
  → b4ctl upload
  → build
  → npu
  → verify
  → collect
  → stop_env.py
```

结果：

| 项目 | 结果 |
|---|---|
| 账号 | 7/7 创建成功 |
| 板号探测 | 7/7 为真实 910B4 |
| `build` | 7/7 通过 |
| `npu` | 7/7 通过 |
| `verify` | 7/7 通过 |
| 产物 | 7/7 返回 `PASS: 4096 bytes from device memory` |
| 停止 | 7/7 stop API 返回 200 |

说明：

- 测试使用短期 2h Notebook，完成后停止；没有注册到生产 `pool.json`。
- 顺序测试时平台会复用刚释放的物理板，因此不同账号可能拿到同一块板；
  这是正常现象。生产池仍必须在**同时注册**时拒绝重复 `physical_device_id`，
  不能因为历史测试过就放行。
- 公开仓库不记录账号名、Notebook ID、板号或 Token。
- 另有一组 API/UI 单元测试：

```bash
python3 -m unittest discover -s tests -v
# 17 tests（11 API/UI + 4 personal renewal + 2 client env）
```

- 池调度测试（WSL/Linux）：

```bash
cd kit/pool
python3 -m unittest test_pool -v
# 9 tests
```

## 2026-12-10 — 维护脚本与入口检查

新增 B 路续租和网络入口文档后，做了以下不触碰生产槽位的检查：

| 检查 | 结果 |
|---|---|
| `python -m py_compile`（API + 新增 Python 脚本） | 通过 |
| `node --check kit/personal/inspect.cjs` | 通过 |
| `bash -n kit/personal/renew_personal.sh` | 通过 |
| 非法槽位名直接退出 | 通过（不会读 `pool.json`） |
| `renew_due.py --dry-run` + 合成 pool/descriptor | 只选中到期的 `-online` 槽位 |
| `renew_due.py --dry-run` + 生产 `pool.json`（只读） | 正确识别到期的 personal 槽位，未改动 |
| `ops/personal-renew.ps1 -DryRun` + 生产 config | WSL 调用成功，rc=0 |
| API `--tls-cert/--tls-key` + 自签证书 `GET /healthz` | `{"ok": true}` |
| `deploy/network/gen-selfsigned.sh` | CA/服务端证书生成，SAN 正确，`openssl verify` 通过 |
| `deploy/network/check-entry.sh` + 自签 TLS API | healthz/public status 通过（根路径和 `/pool`） |
| `deploy/network/check-entry.ps1` + 自签 TLS API | healthz/public status 通过，rc=0 |
| 文档链接/JSON/JS 扫描 | 0 个坏链接，JSON/JS 语法通过 |
| 凭证/真实账号/板号/IP 扫描 | 未命中（只命中扫描命令本身） |

说明：

- **没有执行完整的 B 路续租**。`renew_personal.sh` 会 drain、停止并替换
  live personal Notebook；当前维护任务仍暂停，所以只做静态和干跑检查。
- B 路脚本是可选工具，默认不启用 systemd timer；启用前先跑
  `renew_due.py --dry-run`。
- `renew_due.py` 默认只读；只有 `--apply`（Windows `-Apply`）才会替换
  live personal Notebook。
- API 现在可以不经反向代理直接 HTTPS；Tailscale 仍是一个可选入口示例。

## 2026-12-10 — 公开仓库隐私/完整性审计

| 检查 | 结果 |
|---|---|
| 工作区凭证扫描（Token/Cookie/私钥/GitHub/Tailscale/AWS/Slack） | 未命中 |
| `.git` 可达对象扫描（含旧 staged blob） | 未命中；已 `git gc --prune=now` 清理旧标识/本机路径 blobs |
| 真实账号名、板号、公网 IP、SSH 指纹、`chem` 路径 | 未命中 |
| 截图/图片 EXIF | 无 EXIF；看板只有 `b4-a`…`b4-n` 演示数据 |
| 文档链接 | 0 个坏链接 |
| 代码中硬编码的 `api/b4pool_http.py` 旧副本 | 已删除，统一到 `client/b4pool_http.py` |
| 公开语境 | `kit/lock-validation.json` 去掉旧领域标识块；`test_pool.py` 改用 `job-ab` |
| staging 可运行性 | `client/staging-example` 补齐 `smoke.cpp`，三段脚本与 7/7 通过过的 `kit/smoke` 一致 |
| 维护路径 | `AGENTS.md` 的 `pool_info.py` 改为 `ops/wsl/pool_info.py` |
| 测试 | 17 个 Python 单测 + 9 个池调度测试通过 |

审计后，仓库里保留的敏感值只有占位符（`<TOKEN>`、`<POOL_HOST>`、
`pool.example.com`、`192.168.1.50` 等），没有真实凭证或板号。
