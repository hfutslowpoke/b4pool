# GitHub 访问、克隆与分支

## 1. 仓库

B4Pool 是一个独立开源项目：

```text
https://github.com/<GITHUB_OWNER>/b4pool.git
```

- 代码与文档在同一个仓库；`ui/` 是零依赖看板。
- 写入、改设置、改可见性需要 collaborator 权限或 Token。
- 不建议把整个池主机工作区（含 `accounts/`、`ops/logs/`）直接打包上传。

## 2. 认证

公开仓库匿名可 clone。需要写入时，推荐二选一：

### 2.1 GitHub CLI

```bash
gh auth login
gh auth status
```

### 2.2 Personal Access Token

```bash
export GITHUB_TOKEN="<GITHUB_TOKEN>"   # 只在当前 shell
git clone https://x-access-token:${GITHUB_TOKEN}@github.com/<GITHUB_OWNER>/b4pool.git
```

或让 Git Credential Manager 弹窗保存。

**不要把 Token 写进脚本、README、`.git/config` 的 URL 或提交包。**

## 3. 克隆与 worktree

```bash
git clone https://github.com/<GITHUB_OWNER>/b4pool.git
cd b4pool
git fetch origin
```

需要并行改池工具时用 worktree：

```bash
git worktree add ../b4pool-work -b b4pool/<change> origin/main
```

## 4. 分支规范

```text
b4pool/<topic>       池工具/部署/维护
ui/<topic>           看板
docs/<topic>         文档
fix/<topic>          修复
```

示例：

```text
b4pool/deploy-from-scratch
b4pool/api-token-rotation
ui/queue-eta
docs/pool-operations
```

提交信息：

```text
b4pool: add from-scratch deployment guide
b4pool: make add_card account order config-driven
ui: show per-slot NPU backlog
docs: clarify owner token distribution
```

## 5. 目录约定

```text
b4pool/
├── kit/       池主机工具：create/stop/probe/refresh、coordinator、worker
├── api/       HTTPS 作业 API + 公开状态 API
├── ui/        零依赖看板
├── client/    使用者接入模板
├── deploy/    systemd / refresh 示例
├── ops/       自动维护/唤醒
├── docs/      部署、维护、安全、排错
└── tests/     公共状态 API 与看板服务测试
```

## 6. 不要 push 的情况

- 没有明确要求时，不 push 使用者的工作分支。
- 不把 Cookie/Token/私钥/账号文件加入 Git。
- 不 force-push 别人的分支。
- 不提交 `ops/logs/`、`ops/state/`、`artifacts/`、`*.sqlite`、真实 `env.sh`/`env.ps1`。

需要给维护者看代码时，先在本地 commit，再让对方从同一个 worktree/分支读取。

## 7. GitHub API 备用

如果 `git` 被网络限制，可以用 GitHub API 读文件：

```bash
curl -H "Authorization: Bearer $GITHUB_TOKEN" \
  https://api.github.com/repos/<GITHUB_OWNER>/b4pool/contents/<path>
```

未认证 API 有速率限制；大仓库不要整仓拉取。
