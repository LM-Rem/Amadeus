# 2026-12-22 · Neo-Amadeus 全屏 Live2D 未来科幻前端重做与 ECS 上线

状态：已完成

## 任务与基线

- 执行方：Antigravity；分支：`feat/plan-history`；起始 HEAD：`1dc4fbc`；前序记录：[107](2026-12-22-107-remove-local-count-gate.md)。
- 用户需求：参考提供的 3 张图（PC 登录、PC 全屏 Live2D + 半透明底部对话浮层、手机竖屏 Live2D 特写 + 底部字幕条），彻底重做前端为更纯粹的高级未来科幻感（告别复古做旧与廉价赛博霓虹），除登录页外 Live2D 占满屏幕主体，边角极简图标打开完整功能弹窗（角色/表情/缩放、日程簿、对话历史、设备与会话、整轮连贯朗读）。
- 兼容性红线：未修改既有 `clients/web/`、`clients/current76/`、`clients/avatar86/`、`deploy/https-edge/edge.py` 及 `#85/#88` 冻结槽；未接触真实 API Key 或私钥；未主动触发付费请求；未提交/推送 Git。
- 模型说明：当前会话工具环境无内置 Claude 模型切换选项，直接由本代理按 `frontend-design` 规范完成设计与实现。

## 改动与决定

- 新增全新前端 `clients/live_ui/`（5 个文件）：
  - `index.html`、`live.css`：深曜石炭蓝光学玻璃主题、极细冷银描边、提纯琥珀金 `#E6A34D` 点缀、精密光学坐标微网格与角落校准刻度；全屏登录舱（`TERMINAL ID` + `PASSKEY` + 圆形箭头提交按钮）、全屏 Live2D 主舞台、左上极简状态胶囊、右上 4 个毛玻璃线框图标（角色与表现 / 日程簿 / 对话记录 / 设备与会话）、底部悬浮通透双语对话与语音控制条（支持 PC 宽浮层与手机竖屏安全区适配）。
  - `live.js`：完整对接 `/api/session`、`/api/login`、`/api/logout`、`/api/state`、`/api/agenda`、`/api/delete`、`/api/history`、`/api/devices`、`/api/revoke`、`/api/current76/new`、`/api/current76/show`、`/api/current76/speak`；新增**一键整轮连贯顺序朗读**（自动依次请求并衔接播放全部句段，同时支持单段点击与 `Esc` 硬停止）；通过 `WebAudio AnalyserNode` 实时提取播放音量驱动 Live2D 口型，支持 4 种表情与构图缩放调节。
  - `stage.html`、`stage.js`：复用 `clients/avatar86/pins.json` 33 件 SHA-256 严格本地核验与不透明沙盒（零上传、零外连），升级为 `PIXI.Application({resizeTo: window, autoDensity: true})` 动态全屏自适应渲染——PC 宽屏居中半身构图，手机竖屏大比例特写构图，载入后自动隐藏选材卡片让 Live2D 占满屏幕。
- 更新 `amadeus/web_daily_live.py`：
  - 新增 `_normalize_bilingual()` 自动清洗换行/标点与句段对齐（修复真实 `qwen-flash` 输出 `invalid_voice_text` 问题），并新增有界 `zlib` gzip 解压与脱敏 HTTP/解析错误日志；
  - 新增 `/`、`/live.css`、`/live.js` 与需登录的 `/live-stage-frame`（动态注入 `sha256` CSP 与 `X-Frame-Options: SAMEORIGIN`），并在 `/` 响应头追加 `frame-src 'self'`；保留 `/current76` 作为旧版诊断入口。
- 更新 `deploy/https-edge/ip_edge.py` 与 `deploy/https-edge/nginx-ip.conf.in`：`GET` 白名单加入 `/live.css`、`/live.js`、`/live-stage-frame`；`location /` 的 CSP 加入 `frame-src 'self'`；新增专用 `location = /live-stage-frame` 透传沙盒 `iframe` 的 `sha256` CSP 与 `SAMEORIGIN`。
- 更新 `tests/test_web_daily_live.py` 与 `tests/test_web_ip_edge.py`：覆盖双语对齐清洗、新路由鉴权（未登录 401、登录后 200 + `SAMEORIGIN` + `sha256-` CSP）及 Nginx 配置契约。
- ECS（`120.25.145.99`）热更部署：同步 `web_daily_live.py` 与 `live_ui/*` 至 `/opt/amadeus-daily79/live_override/`，更新 `/opt/amadeus-ip-edge/nginx.conf`，`nginx -t` 通过并重启 `amadeus-daily79.service` 与 `amadeus-ip-edge.service`。

## 验证与限制

- JS 语法检查：`node --check clients/live_ui/live.js`、`node --check clients/live_ui/stage.js` 通过。
- Windows：`python -B -X utf8 -m unittest -v tests.test_web_daily_live tests.test_web_ip_edge tests.test_web_https_edge` → **Ran 11 tests in 0.199s — OK (skipped=4)**。
- WSL Ubuntu：`python3 -B -X utf8 -m unittest -v tests.test_web_daily_live tests.test_web_ip_edge tests.test_web_https_edge` → **Ran 11 tests in 9.019s — OK (skipped=3)**（含 `/live-stage-frame` 401/200/`SAMEORIGIN`/`sha256-` 实测与 6 轮连续文字+语音）。
- ECS 公网严格 TLS 验证（`d:\Desktop\Amadeus-ECS-CA.crt`，零登录/零付费调用）：
  - `GET /` → `200`（含 `stage-app`、`frame-src`）
  - `GET /live.css` → `200`
  - `GET /live.js` → `200`
  - `GET /live-stage-frame` → `401`（未登录拦截正常）
  - `GET /api/session` → `401`
- 文档与格式检查：收尾复跑 `python tools/check_docs.py` 与 `git diff --check`。
- 未测项与边界：本轮未在实体手机或本地浏览器实际加载用户私有 `.av86` 模型截屏验视（留由用户打开 `https://120.25.145.99:18443/` 体验并反馈微调）；`nginx` 联测 3 项因本机/WSL 未装 `nginx` 跳过，已在 ECS 实际 `nginx/1.28.3` 通过 `nginx -t` 与公网路由验证。

## 断点与下一步

- 全新 Neo-Amadeus 前端已部署上线至 `https://120.25.145.99:18443/`。
- 用户下一步：刷新网页（建议 `Ctrl+Shift+R` 清缓存）登录体验新界面，点击中央「载入本机 Live2D 角色」选择本地 `.av86` 包（或 `kurisu-new` + `runtime` 目录）即可全屏渲染，如对字号、比例、位置、光影有进一步审美微调，随时反馈即可热更。
