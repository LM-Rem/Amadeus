# 2026-12-22 · 浏览器电脑算力控制与验收

状态：已完成

## 任务与基线

- Dot 子代理（GPT-6.2 Astra Ultra）；feat/plan-history，起点 ba7fe80。已读取维护约定、路线图与 [双向同步统筹](2026-12-22-09-sync-coordination.md)。已存在其他代理的第三阶段交接，保留所有原改动。
- 服务端、电脑 worker、LAN 独立并行。本路独占浏览器和用户入口文档，以 W2、W4 文字部分为目标；不接真实模型或开放局域网。

## 改动与决定

- 与服务路约定路径为 /api/compute、/api/compute/start、/api/compute/status、/api/compute/cancel；旧模拟聊天保留为显式选择，推理与保存分开。只列已注册模型；失效时保留为不可选，不偷偷切走。取消、失联、未确认回执有各自提示；只有用户可重新发送。界面不持久保存草稿、操作号、选择或会话正文。
- 改动 `clients/web/{index.html,app.js,style.css,verify-ui.mjs}` 和 README、API、测试与验收标准、开发路线图；独立电脑隐藏同步控制，无语音。本次不增依赖、不安装证书、不更改防火墙或打开实际 LAN。旧 W1/W5 不开算力即沿用原入口。

## 验证与限制

- `node clients/web/verify-ui.mjs --compute --captures`：真实隔离 Edge + HTTP 回环双进程，选择 fixture-b，云库单份；取消 fixture-a 没有写入；丢失 start 的成功回执后浏览器未擅自重发；原操作号核对只有一份。停止电脑后原选择禁用，使用同一电脑库缩减至 fixture-b 重启后仅 b 可选。停止模拟云，冷启独立电脑、对话和日程均成功；撤权清屏。360×820 和 1280×840 无水平溢出，输入及发送在首屏。外部页面请求与 JS 异常都为 0。截图在本机忽略目录 `build/w2-web-ui/run-GRMKfq/`。
- 普通 `node clients/web/verify-ui.mjs`：W1 的 360、800、1280 宽度、漏回执与撤权通过；`--replicas`：原双节点十组检查通过，包括真实进程断开/恢复、离线编辑、历史、删除与撤权。两者外部请求和 JS 异常均 0。两份 JS 的 node --check 和本路 git diff --check 通过。`python -B -X utf8 tools/check_docs.py` 此时 368 份、66 决策通过。
- 并行开发时早 Cloud 进程与新增配对身份协议后的 PC 混用，一次看不到新目录；在相同源码上同时重启后，用原库验证缩减目录重新注册通过。不要把本机两进程、模拟模型或响应式视口当作真实公网、手机或 Gemma 验收。完整 Python 回归由主控统一报告。

## 断点与下一步

- 由[本轮主记录](2026-12-22-14-pc-compute-coordination.md)收口，复验从 README 的第三阶段文字入口或 `--compute` 开始。真实同网 HTTPS 依[电脑独立服务指南](../第三阶段电脑独立服务.md)另行授权；云端语音与浏览器角色属下一阶段。
- 测试启动的浏览器和服务均已退出，未提交、未暂存、未推送。
