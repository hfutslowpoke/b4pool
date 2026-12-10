# 开源发布检查清单

发布前按顺序执行。不要跳过凭证扫描。

## 1. 工作区

```bash
git status --short
git diff --check
```

- 只应有预期文件；
- 不应有 `ops/logs/`、`ops/state/`、`*.sqlite`、`artifacts/`、`client/env.sh`、
  `client/env.ps1`、`client/token.txt`；
- 不应有 `__pycache__/`、`*.pyc`、`node_modules/`；
- 不应有 B 路证据目录（`renew-*`、`create-responses.ndjson`、`*-ui.txt`）；
- 不应有证书/私钥（`*.pem`、`*.key`、`*.crt`、`*.p12`、`*.pfx`）。

## 2. 凭证扫描

```bash
git grep -n -E "b4p_[A-Za-z0-9_-]{20,}|GITCODE_(ACCESS|REFRESH)_TOKEN=[A-Za-z0-9._-]{20,}|HWWAFSESID=[A-Za-z0-9%._-]{20,}|BEGIN .*PRIVATE KEY" -- '*.py' '*.json' '*.sh' '*.ps1' '*.js' '*.cjs'
```

如果命中：

1. 不要 commit；
2. 从工作区删除；
3. 如果已经进入历史，用 `git filter-repo` 清理；
4. 轮换泄露的 Token/Cookie。

同时人工检查：

- 文档里是否还有真实主机名、Tailscale 域名、IP、SSH 指纹；
- `docs/EXAMPLE-DEPLOYMENT.md` 是否仍是占位符；
- `docs/NETWORK-RUNBOOK.md` 和 `deploy/network/` 是否只有
  `pool.example.com` / `pool.lan` / `<...>` 占位符；
- 截图里是否出现真实作业名、账号、Token；
- `client/env.*` 是否只有 `<PLACEHOLDER>`；
- `kit/personal/` 是否只有通用槽位名（`b4-example-online`），没有真实账号；
- `ops/` 是否没有真实板号、Notebook ID、provider 响应。

## 3. 测试

```bash
python3 -m unittest discover -s tests -v
python3 ui/dev_server.py --port 8787   # 手动看一遍
```

`kit/pool/test_pool.py` 需要 WSL/Linux + `websocket-client`：

```bash
cd kit/pool
pip install -r ../requirements.txt
python3 -m unittest test_pool -v
```

## 4. 看板检查

- 打开 `/` 和 `/pool/` 都能看到看板；
- 没有 API 时显示“演示模式”，不是错误页；
- 有 API 时显示“实时”，控制台无错误；
- 公开状态响应里没有 `owner`、`job`、`notebook_id`、`physical_device_id`；
- 主题切换、刷新、移动端布局正常；
- CSP 不阻塞资源。

## 5. 仓库设置

- 选择 License（本仓库默认 MIT）；
- 添加 README 截图；
- 如需 GitHub Actions：把 `ci/github-actions-tests.yml` 复制到
  `.github/workflows/tests.yml`；
- 设置 Security Advisory / 私密报告渠道；
- 不要上传 `.git` 以外的池主机目录。

## 6. 首次发布

```bash
git init -b main
git add .
git commit -m "feat: initial open-source B4Pool"
git remote add origin https://github.com/<GITHUB_OWNER>/b4pool.git
git push -u origin main
```

如果之前已经提交过凭证，**不要**直接 push 当前历史；先清理历史并轮换凭证。

## 7. 发布后

- 用匿名窗口 clone 一次，确认没有私有文件；
- 跑一遍 `python3 ui/dev_server.py`；
- 检查 CI（如启用）是否通过；
- 在 README 里写清楚“如何申请 Owner Token / 如何部署”；
- 监控 `api-audit.log` 和公开状态请求量。
