# 常见错误与恢复

## 1. 池 API

| 现象 | 原因 | 处理 |
|---|---|---|
| 401 invalid token | Token 过期/吊销/拼错 | 重新签发 Token 或检查 `env.sh` |
| 403 | 代理/WAF/网关 | 用 HTTPS 443；不要把 8443 当 HTTP |
| 404 no such job | 作业 ID 不属于该 owner | 检查前缀和 owner |
| 409 job ID already used | 同一 ID 提了不同源码 | 换新 ID |
| 409 artifacts not ready | 作业还没到终态 | 轮询 `job` 到 done |
| 413 | 包太大 | 压缩 ≤64 MiB / 解压 ≤256 MiB |
| 429 | 请求太快 | 降低轮询频率 |
| 连接超时 | 本机网络/代理 | 用 API 公网地址；或本机 `127.0.0.1:8790` |

## 2. 池作业

- `queued` 长时间不动：所有槽位都在跑别人的作业，等；或联系维护者。
- `failed`：看 `artifacts/stages/*/run.log`，常见是编译错误、CANN 未激活、形状不匹配。
- `lost`：Notebook 到期/换板，作业丢失；换新 ID 重跑。
- 槽位 `expired`：需要维护者重建 10h Notebook。
- 同板重复：平台把多个 Notebook 分到同一张物理卡，池拒绝注册；等下一次分配。

## 3. SSH

| 现象 | 原因 | 处理 |
|---|---|---|
| `kex_exchange_identification: Connection closed` | 出站代理做 TLS Inspection，只允许 HTTP | 改用 HTTPS API |
| `Connection timed out` | 8443 被网络拦截 | 改用 HTTPS API 或本机 127.0.0.1:2222 |
| 主机指纹不符 | 中间人/入口变化 | 核对维护者提供的 `SHA256:...` |

## 4. GitCode API

- 旧 `gitcode.com/aihub/...` 已 404；新网关是 `web-api.gitcode.com`。
- 请求必须带 `HWWAFSESID/HWWAFSESTIME` Cookie，否则 CloudWAF 418。
- Token 刷新端点：`https://web-api.gitcode.com/uc/api/v1/user/token/refresh`。
- 账号 Cookie 过期时，重新从浏览器导出 `NAME=VALUE` 格式并替换
  `~/.config/b4pool/default/accounts/<account>.cookies`。

## 5. WSL/路径

- Windows 路径：`C:\path\to\b4pool\...`
- WSL 路径：`/mnt/c/path/to/b4pool/...`
- `~` 在 WSL root 下是 `/root`；池账号文件在
  `/home/b4pool/.config/b4pool/default/accounts/`。
- 如果以 `b4pool` 用户运行，同一个路径就是
  `~/.config/b4pool/default/accounts/`。

## 6. 资源池租约

- 10h 租约到期后 Notebook 会被平台回收；池槽变 `expired`。
- 维护者需要重新 `create_env.py` → `probe_notebook.py` → `manage_slot.py register/open`。
- 平台可能给重复板；池只注册唯一 `physical_device_id`。

## 7. Windows CRLF 与 WSL 脚本

- `client/env.sh`、`staging/*.sh` 必须是 **LF**。CRLF 会让 `source env.sh` 后的
  `B4POOL_TOKEN` 末尾带 `\r`，API 返回 `401 missing/invalid token`。
- 修复：

  ```bash
  dos2unix client/env.sh
  dos2unix client/staging-example/*.sh
  ```

- 用 Git 的 `.gitattributes` 固定 `*.sh text eol=lf`，可以避免再次出现。

## 8. 自动维护与唤醒

- 入口：`../ops/README.md`。
- Windows 计划任务：`B4Pool-Agent-Wake`，默认每 30 分钟，持续 5 小时。
- 先跑确定性维护（2h <60 分钟、10h <90 分钟轮换），再唤醒 `pool-ops` agent。
- 日志：`ops/logs/`；状态：`ops/state/`。
- 暂停：`Disable-ScheduledTask -TaskName B4Pool-Agent-Wake`。
