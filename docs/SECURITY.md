# 凭证与安全边界

## 1. 这个仓库不包含什么

| 类型 | 例子 | 位置 |
|---|---|---|
| GitCode Cookie | `*.cookies` | 池主机 `~/.config/b4pool/<env>/accounts/` |
| OAuth Token | `*.oauth`、`*.refresh` | 同上 |
| Owner Token | `b4p_...` | 维护者私下分发；本地 `client/env.sh` 或 `env.ps1` |
| API Token 库 | `api-tokens.json` | 池主机 `~/.config/b4pool/<env>/` |
| SSH 私钥 | `id_*`、`*.pem`、`*.key` | 本机 `~/.ssh/` |
| 运行日志 | `ops/logs/*`、`artifacts/*` | 本地运行时生成 |

`.gitignore` 已排除这些路径；打包/提交前仍应再扫一遍。

## 2. Token 怎么分发

- 每个使用者一个 Owner Token（`b4p_...`），owner 与作业隔离。
- 维护者通过私下渠道发送，不写进 Issue、README、群聊、提交包。
- 使用者只把 Token 写进本地 `client/env.sh` / `env.ps1`，不要写进源码。
- Token 有有效期；过期后向维护者要新的，不要复用别人的。

## 3. 文件权限

池主机：

```bash
chmod 700 ~/.config/b4pool ~/.config/b4pool/<env>
chmod 700 ~/.config/b4pool/<env>/{accounts,notebooks,state}
chmod 600 ~/.config/b4pool/<env>/accounts/*
chmod 600 ~/.config/b4pool/<env>/api-tokens.json
```

Windows 本地：

- `env.ps1`、`env.sh`、`token.txt` 只放在自己的工作区。
- 不要把整个工作区压缩后发到公开渠道。

## 4. Cookie 的经验教训

真实案例：

```text
Cookie 文件导出：2026-11-30 12:45
access token iat：2026-11-28 17:46
access token exp：2026-12-01 12:43
refresh token JWT exp：2027-01-27
服务端刷新结果：REFRESH_TOKEN_ERROR
Cookie 会话：NOT_LOGIN_ERROR
```

结论：

1. **导出时间 ≠ Token 签发时间**；浏览器里可能带着几天前的小 token。
2. **refresh token 会被浏览器轮换**；导出后继续使用浏览器，旧副本可能失效。
3. 导出时尽量带全 Cookie，尤其是 `GITCODE_ACCESS_TOKEN`、`GITCODE_REFRESH_TOKEN`、
   `HWWAFSESID`、`HWWAFSESTIME`。
4. 导入后立刻验证：

   ```bash
   python3 ~/.local/share/910b4-pool/kit/refresh_tokens.py --account <name>
   ```

5. 如果 refresh 返回 `REFRESH_TOKEN_ERROR`，不要反复重试；重新登录导出。

## 5. 提交前检查

```powershell
# 在 b4pool/ 目录
git status --short
git grep -n -E "b4p_[A-Za-z0-9_-]{20,}|GITCODE_(ACCESS|REFRESH)_TOKEN=|HWWAFSESID=|BEGIN .*PRIVATE KEY" -- '*.py' '*.json' '*.sh' '*.ps1' '*.js' '*.cjs'
```

如果命中：

- 不要 commit；
- 从工作区删除；
- 如果已经进入历史，使用 `git filter-repo` 或重新建分支，并轮换泄露的 Token。

## 6. 最小暴露原则

- 使用者只知道自己 owner 的 Token，不需要 GitCode 凭据。
- 维护者不把私钥、Cookie 放入共享工作区。
- 日志里如果出现 Token（例如 401 错误回显），不要提交日志；先脱敏。
- 池的审计日志、作业产物只保留在维护者机器上。

## 7. 出了事怎么办

1. 立即停用/轮换泄露的 Token。
2. 重新生成该 owner 的 Token，更新使用者的 `env.sh`/`env.ps1`。
3. 如果是 GitCode Cookie 泄露：重新登录，导出新 Cookie，旧的全部作废。
4. 如果是 SSH 私钥泄露：从 `authorized_keys` 移除对应公钥，生成新密钥。
5. 清理 Git 历史；不要只删除最新 commit。
