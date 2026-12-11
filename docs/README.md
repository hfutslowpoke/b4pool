# 文档目录

按角色阅读，不要从头翻。

## 维护者

| 文档 | 用途 |
|---|---|
| [`DEPLOY-FROM-SCRATCH.md`](DEPLOY-FROM-SCRATCH.md) | 从空主机建池 |
| [`MAINTAINER.md`](MAINTAINER.md) | 日常维护、槽位生命周期、命令 |
| [`HOW-IT-WORKS.md`](HOW-IT-WORKS.md) | 路由、上传、执行、结果返回 |
| [`OPERATIONS.md`](OPERATIONS.md) | 自动维护/唤醒运行手册 |
| [`ARCHITECTURE.md`](ARCHITECTURE.md) | 组件、状态文件、调度与公开状态契约 |
| [`NETWORK.md`](NETWORK.md) | 入口方案：Tailscale/Caddy/Nginx/Cloudflare/局域网/SSH |
| [`NETWORK-RUNBOOK.md`](NETWORK-RUNBOOK.md) | 逐方案安装、DNS、防火墙、验收、排错 |
| [`SECURITY.md`](SECURITY.md) | 凭证、权限、公开边界 |
| [`GITCODE-LOGIN.md`](GITCODE-LOGIN.md) | 人工登录、Cookie 导出、Agent 导入与验证 |
| [`TAILSCALE-CLIENT.md`](TAILSCALE-CLIENT.md) | Tailscale 固定入口（可选） |
| [`TAILSCALE-RECOVERY.md`](TAILSCALE-RECOVERY.md) | Tailscale 入口故障恢复（可选） |
| [`../kit/personal/README.md`](../kit/personal/README.md) | B 路 personal 续租（可选） |
| [`TROUBLESHOOTING.md`](TROUBLESHOOTING.md) | 常见错误与恢复 |
| [`VALIDATION.md`](VALIDATION.md) | 7 账号 smoke 与测试记录 |
| [`EXAMPLE-DEPLOYMENT.md`](EXAMPLE-DEPLOYMENT.md) | 脱敏部署样例 |

Agent 维护者先读仓库根目录 [`AGENTS.md`](../AGENTS.md)。

## 使用者

| 文档 | 用途 |
|---|---|
| [`../client/ONBOARDING.md`](../client/ONBOARDING.md) | 一页接入：配置、smoke、提交、取回 |
| [`USER.md`](USER.md) | 拿 Token、准备 staging、提交/取回 |
| [`POOL-ACCESS.md`](POOL-ACCESS.md) | HTTPS API / SSH 入口 |
| [`NETWORK.md`](NETWORK.md) | 入口怎么选、证书和反向代理 |
| [`NETWORK-RUNBOOK.md`](NETWORK-RUNBOOK.md) | 照着做：DNS、TLS、防火墙、验收 |
| [`HTTPS-API.md`](HTTPS-API.md) | API 端点、公开状态、看板 |
| [`../client/README.md`](../client/README.md) | 客户端模板与 staging 示例 |
| [`../ui/README.md`](../ui/README.md) | 看板预览与数据契约 |

## 贡献/发布

| 文档 | 用途 |
|---|---|
| [`../CONTRIBUTING.md`](../CONTRIBUTING.md) | 开发、测试、提交规范 |
| [`GITHUB-ACCESS.md`](GITHUB-ACCESS.md) | clone、分支、worktree |
| [`RELEASE-CHECKLIST.md`](RELEASE-CHECKLIST.md) | 开源发布前的脱敏与检查 |
| [`../SECURITY.md`](../SECURITY.md) | 漏洞/凭证泄露报告 |

## 入口

- 项目总览：[`../README.md`](../README.md)
- 看板：[`../ui/index.html`](../ui/index.html)
- 测试：[`../tests/`](../tests/)
