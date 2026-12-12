# B 路 personal 续租（可选）

GitCode 有两种 Notebook 额度，路由不同：

```text
A 路 notebookcann  /learning/...        kit/create_env.py + probe_notebook.py
B 路 personal       /online-action/...  kit/personal/renew_personal.sh
```

A 路可以由 `ops/pool-maintain.ps1` 自动轮换。B 路的创建/停止在 GitCode
网页里完成，不能直接调用 A 路的 `create_env.py`，所以单独放在这里。

> B 路依赖 GitCode 网页结构。页面改版后，`inspect.cjs` 里的按钮名、资源名和
> 镜像名可能需要更新；更新后再跑一次 `--page` / `--resources` 确认。

## 1. 前置条件

- 池主机（WSL/Linux）已经能运行 `kit/` 的 Python 依赖。
- Node.js 18+。
- Playwright + Chromium：

```bash
cd <REPO>/kit/personal
npm install
npx playwright install chromium
```

- 如果池主机只能通过本地反向代理访问 GitCode（WSL 直连超时），
  给 B 路设置统一代理：

```bash
export B4_GITCODE_PROXY=http://127.0.0.1:17897
```

  它会同时用于 Playwright Chromium、`verify_new.py` 和 `b4ctl` 的
  `requests`。只控制浏览器时也可以用 `B4_CHROMIUM_PROXY`。
  用 systemd 运行时，把同一行加成 `Environment=`。不设置时保持原来的
  直连行为。

  协调器的健康检查也需要同样的代理：在本机 `service.env` 里设置
  `GITCODE_NO_PROXY=0`，并把 `HTTPS_PROXY` / `HTTP_PROXY` 指向该代理。

- 该账号的 Cookie 已在：

```text
<B4POOL_DIR>/accounts/<account>.cookies
```

Cookie 怎么登录、怎么导出、Agent 怎么导入和验证，见
[`../../docs/GITCODE-LOGIN.md`](../../docs/GITCODE-LOGIN.md)。

- 该槽位已经在 `pool.json` 里，且 descriptor 有真实 `physical_device_id`。

## 2. 续租一个槽位

Windows 入口（内部调用 WSL 的 `renew_due.py`）：

```powershell
.\ops\personal-renew.ps1 -DryRun
.\ops\personal-renew.ps1 -Apply -Threshold 60 -Max 2
```

配置目录不是 `default` 时加 `-ConfigDir`：

```powershell
.\ops\personal-renew.ps1 -DryRun -ConfigDir /home/b4pool/.config/b4pool/lab
```

WSL/Linux 单槽位：

```bash
cd <REPO>
B4POOL_DIR="$HOME/.config/b4pool/default" \
  bash kit/personal/renew_personal.sh b4-example-online
```

脚本按顺序做：

```text
drain 该槽位
  → 等该槽位 active job 结束（最多 10 分钟，不强停）
  → 停旧 Notebook
  → 通过 GitCode 网页创建新 Notebook（只点一次）
  → 校验新租约是全新的 2h/5h
  → 探测真实 910B4 板号
  → 拒绝与其它 active 槽位重复的板
  → 跑 build/npu/verify smoke
  → register + open 该槽位
```

不会修改其它槽位，不会 push Git，不会把 Cookie 写到仓库。

证据目录默认是：

```text
<B4POOL_DIR>/renew-<slot>.XXXXXX/
```

里面有 provider 响应、页面文本、smoke 结果和旧配置引用；权限 0700/0600，
不要提交或公开。

## 3. 批量检查/续租

只检查，不改池：

```bash
python3 kit/personal/renew_due.py --dry-run --threshold 60
```

只续租到期最近的 2 个：

```bash
python3 kit/personal/renew_due.py --apply --threshold 60 --max 2
```

只处理一个槽位：

```bash
python3 kit/personal/renew_due.py --apply --slot b4-example-online
```

`renew_due.py` 只扫描 descriptor 走 `/online-action/`（或槽位名以 `-online`
结尾）的槽位，按剩余时间排序，逐个调用 `renew_personal.sh`。非 B 路槽位不会
被处理。

## 4. 只读诊断

打开页面并输出可读状态（不创建、不停止）：

```bash
B4_PERSONAL_SLOT=b4-example-online \
B4POOL_DIR="$HOME/.config/b4pool/default" \
B4_PERSONAL_STAGE=/tmp/b4-personal-check \
  node kit/personal/inspect.cjs --page
```

其它模式：

```bash
node kit/personal/inspect.cjs --desk      # 工作台
node kit/personal/inspect.cjs --manage    # Notebook 管理页
node kit/personal/inspect.cjs --timer     # 剩余时长
node kit/personal/inspect.cjs --preview   # 等激活按钮出现
```

`--create` / `--stop` 会改动真实 Notebook；只由 `renew_personal.sh` 调用。

## 5. 手工 descriptor

如果已经保存了 GitCode Notebook detail JSON，可以先转成 descriptor：

```bash
python3 kit/personal/make_descriptor.py detail.json notebooks/b4-example.json \
  --account <account>
python3 kit/probe_notebook.py notebooks/b4-example.json \
  notebooks/b4-example.checked.json
python3 ops/wsl/add_online_slot.py b4-example-online <account> \
  notebooks/b4-example.checked.json --apply
```

`add_online_slot.py` 会先 drain 旧槽位，再 register/open；`--apply` 之前会打印
dry-run 结果。

## 6. 自动运行

`deploy/systemd/b4pool-personal-renew.service` 和 `.timer` 是可选示例：

```bash
sudo cp deploy/systemd/b4pool-personal-renew.* /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now b4pool-personal-renew.timer
```

默认每 30 分钟运行 `renew_due.py --apply --threshold 60 --max 7`。`--max`
应不小于 personal 槽位数量，否则多个 2h 租约可能在下一次定时器触发前过期。
启用前先在池用户下手工跑一次 `--dry-run`，确认它能读到 `pool.json` 和 Playwright。

Windows 计划任务也可以直接调用同一个脚本；不要求使用 systemd。

## 7. 故障处理

| 现象 | 处理 |
|---|---|
| `node is required` | 安装 Node 18+，确认 `node` 在 PATH |
| `Cannot find module 'playwright'` | 在 `kit/personal/` 执行 `npm install` |
| Chromium 启动失败 | `npx playwright install chromium`；检查沙箱/代理 |
| `Wait for drain` | 槽位还有 active job；等作业结束，不要强停 |
| `The provider lease differs` | 页面上的旧 lease 与 descriptor 不一致；先人工确认 |
| `No new execution generation` | GitCode 返回了旧 Notebook；看 `create-responses.ndjson`，重试 |
| `Physical board already present` | 平台又分到重复板；脚本不会注册，等下一轮 |
| `register failed` | 检查租约是否 >15 分钟、drain 是否生效、板号是否重复 |
| `verify` / smoke 失败 | 新 Notebook 已创建但未注册；看 `renewal-smoke-results/`，确认后手工停止或重跑 |
| 中途 Ctrl-C | 再看 `pool.json` 的 `drain` 和 `inspect.cjs --page`，不要盲目重跑 |

## 8. 安全边界

- 不读取、不复制、不提交 `accounts/`、`*.cookies`、`*.oauth`、`*.refresh`。
- 证据目录可能包含 provider notebook ID 和页面文本；只留在池主机。
- `inspect.cjs` 输出会把账号名替换成 `[account]`，但页面文本仍可能有其它
  运行信息；不要直接贴到公开 issue。
- 续租会替换该槽位的 live Notebook；有作业时脚本会先 drain 并等待。
