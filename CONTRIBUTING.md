# Contributing

感谢参与 B4Pool。这个项目同时服务三类人：

- **维护者**：建池、轮换、续租、加卡；
- **使用者**：拿 Owner Token 提交作业、取产物；
- **Agent**：按 `AGENTS.md` 做只读检查或受控维护。

## 1. 开发环境

- Python 3.10+
- Git
- Node 不是必需的；看板是零依赖静态页面。
- 跑测试：

```bash
python3 -m unittest discover -s tests -v
```

`kit/pool/test_pool.py` 依赖 `fcntl` 和 `websocket-client`，请在 WSL/Linux 的池
环境里跑：

```bash
cd kit/pool
pip install -r ../requirements.txt
python3 -m unittest test_pool -v
```

看板预览：

```bash
python3 ui/dev_server.py --port 8787
# http://127.0.0.1:8787/
```

## 2. 提交前检查

```bash
python3 -m unittest discover -s tests -v
git diff --check
git grep -n -E "b4p_[A-Za-z0-9_-]{20,}|GITCODE_(ACCESS|REFRESH)_TOKEN=|HWWAFSESID=|BEGIN .*PRIVATE KEY" -- '*.py' '*.json' '*.sh' '*.ps1' '*.js' '*.cjs'
```

如果命中任何凭证模式：不要 commit，先删除并轮换。

## 3. 代码风格

- Python：标准库优先；遵循现有文件风格；类型注解可用但不要过度。
- 公开 API：`api/public_status.py` 是隐私边界，新增字段前先问“是否会泄露
  owner/job/notebook/board/凭证”。
- 看板：不引入 CDN/外部字体；保持 `ui/` 可离线打开；所有动态文本转义；
  状态 class 使用白名单。
- PowerShell：兼容 Windows PowerShell 5.1；计划任务用隐藏启动。
- 文档：使用 `<PLACEHOLDER>`，不要写真实主机、账号、板号、Token。

## 4. 提交信息

```text
b4pool: add public dashboard status endpoint
ui: show active NPU jobs and ETA
docs: clarify drain-before-rotate rule
fix: reject duplicate physical board on register
test: cover public status privacy
```

## 5. Pull Request

- 说明改动目的、影响范围、如何验证。
- UI 改动附截图（不要包含真实作业名/Token）。
- 涉及安全边界（凭证、公开 API、权限）的改动请单独 PR。
- 不要在一个 PR 里同时做“重构 + 行为变更 + UI 大改”。

## 6. 不接受的改动

- 提交真实 Cookie/Token/账号/私钥/日志/产物。
- 在公开状态中暴露 owner、真实 job ID、notebook_id、板号。
- 为了“凑满槽位”而强停健康作业或停止健康槽位。
- 绕过 `drain`/租约保护直接 stop。
- 引入需要联网 CDN 的 UI 依赖。

## 7. License

贡献即同意以 MIT License 发布，除非文件内另有说明。
