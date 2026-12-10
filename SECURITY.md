# Security Policy

## 不提交的内容

- GitCode Cookie：`*.cookies`
- OAuth / refresh token：`*.oauth`、`*.refresh`
- Owner Token：`b4p_...`
- API Token 库：`api-tokens.json`
- SSH 私钥：`id_*`、`*.pem`、`*.key`
- 运行日志、审计日志、产物：`ops/logs/`、`artifacts/`、`*.sqlite`
- 真实 `env.sh` / `env.ps1` / `token.txt`

## 报告问题

如果发现误提交的凭证、个人数据或许可问题，请不要开公开 Issue 粘贴凭证。
通过 GitHub Security Advisory 或维护者私下渠道联系，并注明文件路径。

## 处理流程

1. 立即吊销/轮换泄露的 Token 或 Cookie；
2. 从工作区删除；
3. 如果已进入 Git 历史，使用 `git filter-repo` 清理并 force-push；
4. 通知受影响的使用者；
5. 检查 `api-audit.log` 是否有异常调用。

## 公开看板边界

`/v1/public/status` 只返回聚合数据：槽位状态、租约剩余、队列长度、阶段分布、
ETA。作业引用是稳定哈希；不返回 owner、真实 job ID、notebook_id、物理板号、
Cookie、OAuth 或 Token。

槽位名会出现在公开看板。建议使用 `b4-a`…`b4-n` 这类中性名称，不要用账号名、
邮箱、真实姓名或主机名作为槽位名。

## 最小暴露

- 每个使用者一个 Owner Token，只看到自己的作业。
- 池主机凭证目录权限 700/600。
- API 默认只监听 `127.0.0.1`，TLS 由任选入口终止（Tailscale/Caddy/Nginx/
  Cloudflare Tunnel/局域网证书），也支持 API 直接 `--tls-cert/--tls-key`。
- 不要把 8790 明文暴露到公网。

更多见 [`docs/SECURITY.md`](docs/SECURITY.md)。
