# 池工具包（kit）

这是一套从 GitCode Notebook 创建到 910B4 作业调度的最小工具集。
它不包含任何账号 Cookie/Token；凭据由维护者导入。

## 1. 文件

| 文件 | 用途 |
|---|---|
| `create_env.py` | 创建 10h/2h Notebook，等待 ready，写 env JSON |
| `stop_env.py` | 停止 Notebook |
| `probe_notebook.py` | 通过 Jupyter 读取真实 910B4 板号、CANN 路径 |
| `refresh_tokens.py` | 用 refresh token 换新 access token |
| `import_account.py` | 从 debug tar.gz 导入单个账号（可选） |
| `b4ctl.py` | Jupyter 连接/上传/下载/执行内核 |
| `jupyter_client_ws.py` | Jupyter WebSocket 客户端 |
| `read_board_serial.py` | 读板号（供 probe 使用） |
| `check_ws.py` | 检查 Jupyter WebSocket |
| `remote_job.py` | 在 Notebook 里跑远程作业 |
| `npu_lock.sh` | NPU 设备锁 |
| `requirements.txt` | Python 依赖 |
| `pool/` | coordinator、worker、槽位管理、systemd 模板 |
| `../api/` | HTTPS 作业 API（客户端在 `../client/`） |
| `smoke/` | 最小 NPU 冒烟测试 |
| `client/staging-example/`（仓库） | 可直接跑通的 staging 示例（smoke.cpp + 三段脚本） |

## 2. 最短路径

```bash
cd ~/.local/share/910b4-pool/kit

# 1) 建 coordinator 配置（会创建 venv、复制 pool.example.json）
bash pool/setup-coordinator.sh

# 2) 创建第一台 Notebook（10h）
~/.config/b4pool/default/.venv/bin/python create_env.py \
  --account <gitcode-account> --ttl 600 \
  --path <NOTEBOOK_PATH> \
  --scan-file <SCAN_FILE> \
  --out ~/.config/b4pool/default/notebooks/slot-a.json

# 3) 探真实板号
~/.config/b4pool/default/.venv/bin/python probe_notebook.py \
  ~/.config/b4pool/default/notebooks/slot-a.json \
  ~/.config/b4pool/default/notebooks/slot-a.checked.json

# 4) 注册到 coordinator
~/.config/b4pool/default/.venv/bin/python pool/manage_slot.py \
  --config ~/.config/b4pool/default/pool.json \
  register slot-a ~/.config/b4pool/default/notebooks/slot-a.checked.json
~/.config/b4pool/default/.venv/bin/python pool/manage_slot.py \
  --config ~/.config/b4pool/default/pool.json open slot-a

# 5) 启动 coordinator
~/.config/b4pool/default/.venv/bin/python pool/b4pool.py \
  --config ~/.config/b4pool/default/pool.json serve
```

> `setup-coordinator.sh` 会创建 `~/.config/b4pool/default/`，并把
> `pool/pool.example.json` 里的占位账号替换成真实账号；如果目标文件已存在则跳过。
> 具体环境名/路径可按 `DEPLOY-FROM-SCRATCH.md` 调整。`<NOTEBOOK_PATH>` /
> `<SCAN_FILE>` 是 GitCode Notebook 里可访问的项目路径和入口文件。

## 3. 账号凭据

`create_env.py` 读取：

```text
$GITCODE_ACCOUNT_DIR/<account>.oauth
$GITCODE_ACCOUNT_DIR/<account>.refresh
$GITCODE_ACCOUNT_DIR/<account>.cookies
```

`cookies` 是每行 `NAME=VALUE`，至少包含：

```text
GITCODE_ACCESS_TOKEN=...
GITCODE_REFRESH_TOKEN=...
HWWAFSESID=...
HWWAFSESTIME=...
```

不要把这三个文件提交到 Git。权限：

```bash
chmod 700 ~/.config/b4pool/default/accounts
chmod 600 ~/.config/b4pool/default/accounts/*
```

## 4. 2h 短租

同一个 `create_env.py` 传 `--ttl 120` 即可。轮换时：

1. `stop_env.py` 停旧 Notebook；
2. `create_env.py --ttl 120` 建新；
3. `probe_notebook.py` 探板；
4. 板号重复就停新、重试；
5. `manage_slot.py register/open`。

也可以直接用 `ops/wsl/rotate_slot.py` 自动完成。

## 5. 冒烟测试

```bash
cd smoke
bash build.sh
bash run_npu.sh
bash verify.sh
```

成功时输出 `PASS: 4096 bytes from device memory` 之类的结果。
CPU 调测可以自己复制一份 staging 并改 `run_npu.sh`，但最终以 NPU 为准。

## 6. 注意

- 所有脚本都假设池用户是 `b4pool`、kit 在
  `~/.local/share/910b4-pool/kit`；换路径时同步修改 `ops/` 和 systemd。
- `create_env.py`/`stop_env.py` 走 `web-api.gitcode.com`；旧
  `gitcode.com/aihub/...` 已不可用。
- `probe_notebook.py` 必须读到真实 `physical_device_id`，否则不要注册。
