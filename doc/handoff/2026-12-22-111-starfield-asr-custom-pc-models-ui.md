# 2026-12-22 · 星空背景、语音识别、自定义多厂商模型、电脑端本地桥接、极简圆形 UI、自动朗读与 Live2D 缓存/布局优化

状态：已完成

## 任务与基线

- 执行方：Antigravity；分支：`feat/plan-history`；起始 HEAD：`cbc0034`；前序记录：[110](2026-12-22-110-live-memory-private-successor.md)。
- 用户 8 项需求全部完成本地离线实现与双平台/真实浏览器验证。
- 范围与红线：未 SSH/部署 ECS、未调用付费 API、未读取真实密钥/口令/用户库、未提交/推送 Git；未修改冻结契约模块与 `AMF1` 数据库结构。

## 改动与决定

- **背景与极简圆形 UI**（`clients/live_ui/{index.html,live.css,live.js}`）：
  - 非纯黑深空星空背景（`#020308` → `#04060d` + 三层纯 CSS 星点与微弱星云，零外部资源）。
  - 移除右上角按钮栏，左上角 Amadeus 徽标改造为唯一圆形展开/折叠按钮（`#btn-menu`），展开为 6 个圆形毛玻璃按钮（私密、角色、日程、记录与溯源、模型设置、设备）；所有图标按钮统一圆形。
  - 底部「朗读」文字按钮改为纯图标圆形语音开关（`#btn-voice-toggle`），**默认开启自动朗读**（`auto_speak: true` 并持久化到服务端设置）；左侧新增圆形麦克风按钮（`#btn-mic`）。
- **语音识别（ASR）与自定义多厂商设置**（新建 `amadeus/web_live_providers.py`）：
  - 提供 `llm`、`tts`、`asr` 三类厂商预设（默认百炼、DeepSeek、OpenAI、智谱 GLM、Kimi、硅基流动、Groq、电脑本地与自定义 OpenAI/Whisper 兼容）。
  - 远端 URL 强制 HTTPS 与 SSRF 公网校验；API Key 仅保存在服务端 `STATE_DIRECTORY/live_settings.json`（POSIX `0600`），GET 接口仅回传 `has_key` / `key_hint`。
  - 新增 `GET/POST /api/live/settings` 与 `POST /api/live/asr`（16 kHz 单声道 PCM16，≤ 30s / 960,000 字节，不写库）。
- **电脑端本地模型桥接**（新建 `amadeus/web_pc_bridge.py` + `Amadeus-PC-Bridge.cmd`）：
  - 电脑端出站轮询 `POST /api/live/pc-bridge/exchange`（独立 `pc-bridge.token` Bearer 鉴权，未配置返回 `404`），暴露本机 **Ollama LLM + Supertonic F1–F5 / LocalKurisu TTS + SenseVoice ASR**。
- **Live2D 秒开缓存与布局稳定**（`amadeus/web_daily_live.py`、`clients/live_ui/{live.js,stage.js,live.css}`）：
  - `/api/live-avatar-pack` 增加 SHA-256 `ETag` 与 `If-None-Match` → `304 Not Modified`。
  - 浏览器端 IndexedDB（`amadeus_live_avatar_v1`）缓存角色包并后台校验 ETag，提供「清除缓存」按钮（撤销设备时自动清除）。
  - `stage.js` 并行执行 33 件 SHA-256 摘要校验并并行加载 `pixi.min.js` 与 `live2dcubismcore.min.js`。
  - `live.js` 通过 `postMessage` 实时同步父窗口视口尺寸给沙盒 `iframe`，`stage.js` 严格先 `app.renderer.resize(w, h)` 再 `applyLayout(w, h)`，修复桌面端窗口突变偏移。
  - `.avatar-stage` 锁定 `100lvh`，`index.html` 加 `interactive-widget=overlays-content`，`live.js` 监听 `visualViewport` 仅抬升 `.dialogue-dock`，`stage.js` 在窄屏高度骤降（键盘弹出）时锁定 `(lockedW, lockedH)`，防止 Live2D 放大或偏移。
- **边缘配置与预览/测试同步**：
  - 同步 `deploy/https-edge/{ip_edge.py,nginx-ip.conf.in,ECS-IP-DEPLOY.md}`（放行 `settings`、`asr` `2m`、`pc-bridge/exchange` `4m`、`If-None-Match` 透传、`Permissions-Policy: microphone=(self)`）。
  - 更新 `amadeus/web_live_preview.py`（支持 `--with-local-pc` 直连本机模型）与 `research/clients/web_live_ui_smoke.mjs`。
  - 新增 `tests/test_web_live_providers.py`，扩展 `tests/test_web_daily_live.py`、`tests/test_web_ip_edge.py`。
  - 同步 `doc/API与通信协议.md`、`doc/测试与验收标准.md`、`doc/项目开发路线图.md`、`doc/adr/0026-备案前公网IP高位端口HTTPS接入.md`。

## 验证与限制

- JS 语法检查：`node --check clients/live_ui/live.js clients/live_ui/stage.js research/clients/web_live_ui_smoke.mjs` 通过。
- 真实隔离 Edge 端到端（含本机私有 `.av86` 与真实 Live2D Core）：
  - `node research/clients/web_live_ui_smoke.mjs`（`legacy-2026`）：`ok: true`，`starryBackdropOk: true`、`singleCircularMenuOk: true`、`autoSpeakDefaultOk: true`、`asrOk: true`、`settingsMaskOk: true`、`avatarLoaded: true`、`etag304Ok: true`、`desktopResizeOk: true`、`mobileKeyboardLockOk: true`、`external: 0`、`exceptions: 0`、`unexpectedFailures: 0`。
  - `node research/clients/web_live_ui_smoke.mjs --successor`（`successor-2027`）：同上全项 `ok: true`（首次与 WSL 并发时因短模拟音频时序竞态偶发超时，单独复跑 12s 通过）。
- Windows 专项：`test_web_live_providers` + `test_web_live_context` + `test_web_daily_live` + `test_web_ip_edge` + `test_web_https_edge` → **Ran 23 tests in 15.346s — OK (skipped=7)**。
- WSL 非 root Linux TLS 专项：同上 5 模块 → **Ran 23 tests in 11.535s — OK (skipped=3)**（含 `settings`、`asr`、`pc-bridge/exchange`、`304` 实测）。
- Windows 全仓门禁：`python -B -X utf8 -m unittest discover -s tests -q` → **Ran 1220 tests in 256.086s — OK (skipped=45)**。
- 文档与格式检查：`python tools/check_docs.py` 与 `git diff --check` 待本条写入后复核。
- 未测项与限制：未热更至线上 ECS；未用真实实体手机软键盘与物理麦克风做实机验收；未向第三方云厂商发起真实 API 调用；`nginx` 联测 3 项因本机/WSL 未装 `nginx` 跳过。

## 断点与下一步

- 本轮全部 8 项需求已完成本地开发与全量验证，无运行中后台任务。
- 待用户决定：是否授权将 `#110` + `#111` 热更至线上 ECS（`120.25.145.99:18443`）、是否配置 `pc-bridge.token` 连接家中电脑本地模型、以及若使用非百炼厂商 API 是否审核调整 `20-egress85.conf` 出口限制。
