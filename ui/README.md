# B4Pool Dashboard

一个零依赖、可离线打开的 910B4 资源池看板。它只读取公开聚合状态，不接触
GitCode Cookie、Owner Token、Notebook ID 或物理板号。

## 1. 预览

在项目根目录：

```bash
python3 ui/dev_server.py --port 8787
```

打开 <http://127.0.0.1:8787/>。没有 API 时看板会显示内置演示数据，并在顶部
明确标注“演示模式”。

## 2. 随 API 一起提供

`api/b4pool_api.py` 默认从 `../ui` 提供静态文件：

```text
GET /                 看板（也支持 /pool/）
GET /ui/assets/*      静态资源
GET /v1/public/status 公开聚合状态（无需 Token）
```

启动 API 后打开 `http://127.0.0.1:8790/` 即可。经 Tailscale 暴露时通常是
`https://<POOL_HOST>/pool/`。

## 3. 数据契约

`/v1/public/status` 返回 `b4pool.public-status.v1`（机器可读 schema 在
`../api/public-status.schema.json`），只包含：

- 槽位：名称、状态、租约剩余、NPU 是否忙、上游作业数、NPU 队列秒数；
- 队列：哈希后的作业引用、阶段、提交/等待时间、预算、预计开始/完成秒数；
- 汇总：在线槽位数、排队数、活动 NPU 数、阶段分布、ETA。

不包含：owner、真实 job ID、notebook_id、物理板号、Cookie、OAuth、Token、
API 审计日志或产物内容。

槽位名会显示在看板上；部署时请使用中性名称（如 `b4-a`…`b4-n`），不要用
账号名、邮箱或主机名。

ETA 是估算：看板把每个在线槽位的 NPU backlog 折算成虚拟完成时间，再按提交
顺序为排队作业寻找最早可完成的槽位；保留 15 分钟租约保护。实际调度仍由
`kit/pool/worker.py` 决定。

## 4. 主题与可访问性

- 深色/浅色主题，跟随系统或手动切换；只写入 `localStorage`，不使用 Cookie。
- 支持键盘焦点、`prefers-reduced-motion`、移动端布局。
- 所有动态文本都经过转义；状态 class 使用白名单。

## 5. 修改 UI

```text
ui/
├── index.html
├── assets/
│   ├── app.js
│   └── styles.css
└── dev_server.py
```

修改后刷新即可，无需构建步骤。若新增 API 字段，先在
`api/public_status.py` 的契约中定义，再在 `app.js` 中消费；不要在 UI 里
读取 `jobs.sqlite` 或 `pool.json`。
