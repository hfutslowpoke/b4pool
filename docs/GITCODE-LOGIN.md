# 如何使用 Cookie 登录 GitCode（B4Pool）

> 结论先说：**Agent 不应该用账号密码登录 GitCode**。
> 正确做法是：人工在浏览器登录一次，导出 Cookie；Agent 只负责把 Cookie
> 导入池主机并验证。密码、短信验证码、扫码和二次验证都不要交给 Agent。
>
> 本文是公开文档，**不能写真实 Cookie**。真实 Cookie 只放在池主机的
> `accounts/` 目录，权限 `0600`，不进入 Git、聊天、Issue 或截图。

本文适用于 A 路 `create_env.py` / `probe_notebook.py` 和 B 路
`kit/personal/renew_personal.sh` 的账号维护。

## 0. 最短路径（只使用 Cookie）

如果只想尽快让一个账号恢复登录，按这 5 步做：

```text
1. 账号本人在浏览器登录 https://gitcode.com/
2. DevTools → Application → Cookies → https://gitcode.com
3. 导出完整 Cookie 为 NAME=VALUE 行，保存为 <ACCOUNT>.cookies
4. 在池主机用 install-cookies.py 导入 accounts/，权限 0600
5. 用 inspect.cjs --page 或 probe_notebook.py 验证不是“登录”页
```

Cookie 文件模板（**值必须是真实值，本文只放占位符**）：

```text
GITCODE_ACCESS_TOKEN=<access-token>
GITCODE_REFRESH_TOKEN=<refresh-token>
HWWAFSESID=<waf-session-id>
HWWAFSESTIME=<waf-session-time>
```

注意：

- 不要只复制 `GITCODE_ACCESS_TOKEN`；B 路网页还需要 `HWWAFSESID` 等会话 Cookie；
- 不要给值加引号，不要写成 JSON，不要带 `Cookie:` 前缀；
- 旧 Cookie 可能已经退出登录；页面显示“登录”时必须重新导出，不能复用旧文件。

## 1. 三种凭据分别是什么

| 文件 | 用途 | 谁在用 |
|---|---|---|
| `accounts/<account>.cookies` | 浏览器会话，含 `GITCODE_ACCESS_TOKEN`、`HWWAFSESID` 等 | A 路请求、B 路 Playwright |
| `accounts/<account>.oauth` | OAuth access token | A 路 API 请求 |
| `accounts/<account>.refresh` | OAuth refresh token | `refresh_tokens.py` |

目录默认是：

```text
<POOL_DIR>/accounts/
```

例如生产环境：

```text
/home/b4pool/.config/b4pool/chem/accounts/
```

**关键区别：**

- `.oauth` 没过期，不代表网页还登录着；
- 浏览器页面显示“登录 / 请登录后访问 Notebook”，说明 `.cookies` 的
  `HWWAFSESID` 会话已经失效；
- 这种情况下，只刷新 OAuth Token 不够，必须重新导出完整 Cookie。

## 2. 人工登录并导出 Cookie

### 2.1 人工登录

在池主机的浏览器里打开：

```text
https://gitcode.com/
```

用账号本人登录。GitCode 可能要求：

- 微信扫码；
- 短信验证码；
- 密码；
- 二次验证。

这些步骤由**账号本人**完成，不要保存密码，也不要把密码发给 Agent。

### 2.2 从浏览器导出

Chrome / Edge：

1. 登录后按 `F12` 打开 DevTools；
2. `Application` → `Storage` → `Cookies` → `https://gitcode.com`；
3. 找到并复制这些 Cookie 的 `Name` / `Value`：
   - `GITCODE_ACCESS_TOKEN`
   - `GITCODE_REFRESH_TOKEN`
   - `HWWAFSESID`
   - `HWWAFSESTIME`
4. 建议把该域名下的其它 Cookie 也一起导出，避免 WAF 会话不完整。

Firefox：

```text
Storage → Cookies → https://gitcode.com
```

也可以使用 Cookie 导出扩展，但导出后必须转换成下面的纯文本格式。

### 2.3 Cookie 文件格式

文件名：

```text
<account>.cookies
```

内容一行一个 `NAME=VALUE`，不要带 `Cookie:` 前缀，不要加引号，不要用 JSON：

```text
GITCODE_ACCESS_TOKEN=...
GITCODE_REFRESH_TOKEN=...
HWWAFSESID=...
HWWAFSESTIME=...
```

如果缺少 `HWWAFSESID` / `HWWAFSESTIME`，CloudWAF 可能返回 418 或让页面回到登录页。

### 2.4 文件权限

```bash
chmod 700 <POOL_DIR>/accounts
chmod 600 <POOL_DIR>/accounts/<account>.cookies
```

Cookie 是明文凭据；仓库和日志里都不能出现。建议池主机开启磁盘加密。

## 3. Agent 导入 Cookie

### 3.1 推荐：用 `install-cookies.py`

先把人工导出的文件放到一个私密临时目录：

```text
/secure/gitcode-export/<account>.cookies
```

打包：

```bash
tar -czf /secure/gitcode-<account>.tgz \
  -C /secure/gitcode-export <account>.cookies
```

导入到一个**全新的临时目录**（避免覆盖时被旧文件拒绝）：

```bash
tmp="$(mktemp -d)"
python3 kit/pool/install-cookies.py "$tmp" --expect-count 1 \
  < /secure/gitcode-<account>.tgz
```

`install-cookies.py` 会从 Cookie 中派生：

```text
<account>.cookies
<account>.oauth
<account>.refresh
```

然后覆盖到正式目录：

```bash
install -m 600 "$tmp/<account>.cookies" \
  "<POOL_DIR>/accounts/<account>.cookies"
install -m 600 "$tmp/<account>.oauth" \
  "<POOL_DIR>/accounts/<account>.oauth"
install -m 600 "$tmp/<account>.refresh" \
  "<POOL_DIR>/accounts/<account>.refresh"
rm -rf "$tmp"
```

如果要保留旧凭据，先把旧文件移动到只有维护者可读的备份目录，不要留在仓库或共享目录。

### 3.2 手工更新（没有 tar 时）

直接把人工导出的 `<account>.cookies` 覆盖到：

```text
<POOL_DIR>/accounts/<account>.cookies
```

再从 Cookie 里提取 `GITCODE_ACCESS_TOKEN` 和 `GITCODE_REFRESH_TOKEN`，分别写入：

```text
<POOL_DIR>/accounts/<account>.oauth
<POOL_DIR>/accounts/<account>.refresh
```

每个文件末尾保留一个换行，权限 `0600`。

## 4. Agent 验证登录是否有效

### 4.1 检查文件存在且权限正确

```bash
ls -l <POOL_DIR>/accounts/<account>.cookies
stat -c '%a %n' <POOL_DIR>/accounts/<account>.cookies
```

只检查存在和权限，不要把内容打印到终端或聊天。

### 4.2 A 路：刷新/探测

```bash
GITCODE_ACCOUNT_DIR="<POOL_DIR>/accounts" \
  python3 kit/refresh_tokens.py --account <account>
```

如果返回 `REFRESH_TOKEN_ERROR`，说明 refresh token 已失效，必须重新登录导出。

再用已有 descriptor 做只读探测：

```bash
python3 kit/probe_notebook.py \
  <POOL_DIR>/notebooks/<slot>.json \
  /tmp/<slot>.checked.json
```

能读到真实 `physical_device_id` 才算 Cookie 可用。

### 4.3 B 路：打开页面看是否登录

```bash
cd <REPO>/kit/personal
mkdir -p /tmp/b4-login-check

B4POOL_DIR="<POOL_DIR>" \
B4_PERSONAL_SLOT="b4-example-online" \
B4_PERSONAL_STAGE=/tmp/b4-login-check \
B4_PLAYWRIGHT_MODULE=playwright \
node inspect.cjs --page
```

正常应看到 Notebook 页面内容，例如：

```text
我的 Notebook
在线开发调试环境，支持 NPU / CPU 多种算力
Notebook 已停止
激活 Notebook
```

如果看到：

```text
登录
请登录后访问 Notebook。
```

说明 Cookie 会话已失效。**不要继续重试创建/停止**，让账号本人重新登录并导出 Cookie。

## 5. Agent 决策树

```text
Cookie 文件不存在
  → 停止，要求人工登录并导出；不要尝试猜密码

页面显示“登录”
  → 停止，要求人工重新导出完整 Cookie

refresh_tokens.py 返回 REFRESH_TOKEN_ERROR
  → 停止，要求人工重新登录

缺少 HWWAFSESID / HWWAFSESTIME
  → 要求重新导出完整 Cookie，不要只复制 OAuth Token

probe_notebook.py 能读到真实板号
  → A 路可用

inspect.cjs --page 能看到 Notebook 页面
  → B 路可用
```

## 6. 为什么不建议 Agent 用密码登录

- GitCode 可能要求扫码、短信、验证码或二次验证；
- 把密码写进配置、脚本、聊天或 Git 都是高风险；
- 自动化登录容易触发风控；
- Cookie 可以单独吊销、轮换，比保存密码更容易控制影响范围。

如果必须人工登录，由账号本人在自己的浏览器完成；Agent 只接收导出后的 Cookie。

## 7. 安全规则

- 不把 `*.cookies`、`*.oauth`、`*.refresh` 提交到 Git；
- 不把 Cookie 发到 Issue、群聊、截图或公开文档；
- 不在终端 `cat` 整个 Cookie 文件；
- 目录 `0700`，文件 `0600`；
- 泄露后立即在 GitCode 退出登录/改密码，并重新导出；
- 定期轮换；不要把旧 Cookie 留在 `/tmp`、桌面或共享目录。

## 8. 为什么本文不附真实 Cookie

- 公开文档会被所有人看到；Cookie 等于账号接管凭据；
- 旧 Cookie 可能已经退出登录，附上也不能用；
- 真实 Cookie 只应存在于池主机 `accounts/`，权限 `0600`；
- 需要更新时，由账号本人在本机重新登录并导出，不要发给 Agent 或聊天。

如果你只是想让 Agent 会用，给它本文和 `accounts/` 路径即可；不要把真实值
写进提示词。

## 9. 最短检查清单

```text
[ ] 人工已在浏览器登录 GitCode
[ ] 已导出完整 Cookie（含 HWWAFSESID / HWWAFSESTIME）
[ ] <POOL_DIR>/accounts/<account>.cookies 存在且 0600
[ ] .oauth / .refresh 已同步
[ ] refresh_tokens.py 不报 REFRESH_TOKEN_ERROR
[ ] B 路 inspect.cjs --page 不显示“登录”
[ ] 没有把 Cookie 内容打印或提交
```
