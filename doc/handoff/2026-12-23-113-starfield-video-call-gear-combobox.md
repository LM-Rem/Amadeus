# 2026-12-23 · Live2D 深空星空背景修复、多模态视频通话、齿轮图标与自定义组合下拉菜单

状态：已完成

## 任务与基线

- 执行方：Antigravity；分支：`feat/plan-history`；起始 HEAD：`cbc0034`；前序记录：[112](2026-12-22-112-ecs-hotupdate-110-111-pc-bridge.md)。
- 用户需求（4 项）：
  1. 修复 Live2D 白色背景，改为带星空感的深黑色背景；
  2. 新增类似视频通话的功能：右上角摄像头小窗，发消息时附带当前画面截图发给模型（仅当模型支持多模态视觉才可开启）；
  3. 将「设置」图标从类灯/太阳图标更换为标准齿轮图标；
  4. 将模型与语音设置里的 `<datalist>` 改为真正可点击三角展开且支持手动输入的自定义下拉菜单（修复电脑端气泡弹窗与手机端左上角错位）。
- 边界：未部署/热更 ECS，未提交或推送 Git，未改动冻结模块。

## 改动与决定

1. **Live2D 深空星空背景**（`clients/live_ui/stage.html`、`clients/live_ui/live.css`）
   - 根因：父页 `index.html` 为 `color-scheme: dark`，而沙盒 `stage.html` 缺失 `color-scheme: dark`，导致跨色彩方案 `iframe` 被浏览器强制垫白底。
   - 修复：为 `stage.html` 添加 `<meta name="color-scheme" content="dark">`、`:root { color-scheme: dark; }` 与画布后方多层 `.starfield`（星云、微星、中亮星、闪烁星、暗角）；`.avatar-stage iframe` 增加 `color-scheme: dark` 与深黑兜底底色。
2. **多模态视频通话与视觉能力门禁**
   - `amadeus/web_live_providers.py`：补全各厂商 `models` 候选列表；新增 `model_supports_vision()` 与 `resolve_llm_vision()`（支持 `llm.vision`: `auto`/`on`/`off` 覆写）；`call_openai_chat(..., image_b64=...)` 兼容 OpenAI 多模态 `image_url`。
   - `amadeus/web_pc_bridge.py`：过滤 Ollama `embed` 模型；通过 `POST /api/show`（缓存 + 名称兜底）探测 `llm_vision_models`；`PCBridgeHub` 与 `LocalPCExecutor` 支持转发 `image_b64` 至 Ollama `/api/chat` `images`。
   - `amadeus/web_daily_live.py`、`amadeus/web_live_preview.py`：新增纯内存 `_VisionFrameStore`（30s TTL、上限 4 帧、一次性消费即毁、退出/撤销即清）；新增 `POST /api/live/vision/frame`（鉴权/Origin/CSRF/`X-Amadeus-Op`/JPEG 魔数/512 KiB/非视觉模型 `409`）；`/api/live/status` 与 `/api/live/settings` 暴露 `llm_vision`；`Permissions-Policy` 更新为 `camera=(self), microphone=(self), geolocation=()`。
   - `deploy/https-edge/ip_edge.py`、`deploy/https-edge/nginx-ip.conf.in`：新增 `/api/live/vision/frame`（`client_max_body_size 1m`、`X-Amadeus-Op`）与 `camera=(self)`。
   - `clients/live_ui/{index.html,live.css,live.js}`：菜单新增 `#btn-video`，右上角新增悬浮 `#video-pip`（切换前后摄/关闭/快门闪烁）；非视觉模型禁止调用摄像头并引导去设置；模型切换为非视觉时自动关闭摄像头；发送消息时抓拍（最大边 640px JPEG q=0.72）并绑定同 `op_id`。
3. **设置齿轮图标**（`clients/live_ui/index.html`）
   - 将 `#i-settings` 更换为标准齿轮路径，并新增 `#i-video`、`#i-flip`、`#i-chevron`。
4. **自定义可编辑组合下拉菜单**（`clients/live_ui/{index.html,live.css,live.js}`）
   - 移除原生 `<datalist>`，为 `#set-model` / `#set-voice` 改为 `.combo-wrap`（输入框 + 可点击三角 `.combo-toggle` + 紧贴正下方的 `.combo-menu`）；点击三角显示全部候选，输入实时过滤，视觉模型显示 `视觉` 标签；`Escape` 仅收起菜单不误关弹窗；新增 `set-vision` 下拉项；`<select>` 选项深色适配。
5. **协议与验收文档**：同步 `doc/API与通信协议.md`、`doc/测试与验收标准.md`。

## 验证与限制

- Windows 专项：`python -B -X utf8 -m unittest -v tests.test_web_live_providers tests.test_web_daily_live tests.test_web_live_context tests.test_web_ip_edge` → **Ran 29 tests in 0.451s — OK (skipped=6)**。
- WSL（非 root `irem`）：同组 29 个测试 → **Ran 29 tests in 11.860s — OK (skipped=1，缺 nginx)**。
- 真实隔离 Edge 端到端：`node research/clients/web_live_ui_smoke.mjs` → **`ok: true`**（含 `stageStarfieldDarkOk`、`gearIconOk`、`customComboboxOk`、`videoGateOk`、`avatarLoaded`、`etag304Ok`、`desktopResizeOk`、`mobileKeyboardLockOk`、`autoSpeakDefaultOk`、`asrOk`、`settingsMaskOk`、`multiTurnMemoryOk`、`autoFaceOk`、`provenanceAndDeletionOk`、`privateIsolationOk`，`external: 0`、`exceptions: 0`、`unexpectedFailures: 0`、`realProviderCalls: 0`）。注：首跑与 WSL 并行时曾偶发 0.52s 模拟音时序超时，单独复跑 16s 一次通过。
- 文档与空白：`python tools/check_docs.py`（见回复确认）与 `git diff --check` → `0`。
- 限制：未在真机手机摄像头上实测；未提交或推送 Git。

## ECS 热更上线（已获用户确认）

- 上传 8 个文件（`web_daily_live.py`、`web_live_providers.py`、`web_pc_bridge.py` 及 `clients/live_ui/{index.html,live.css,live.js,stage.html,stage.js}`）至 `/opt/amadeus-daily79/live_override/`（无 BOM UTF-8 LF，`root:root 0644`）。
- 渲染并上传 `nginx.conf` 至 `/opt/amadeus-ip-edge/nginx.conf`（13500 bytes，无 BOM UTF-8 LF，`root:root 0644`），`nginx -t -p /opt/amadeus-ip-edge -c /opt/amadeus-ip-edge/nginx.conf` 通过。
- 重启 `amadeus-daily79.service` 与 `amadeus-ip-edge.service`，均为 `active`；`journalctl` 正常启动 `https://127.0.0.1:18779/`。
- 公网严格 TLS（`d:\Desktop\Amadeus-ECS-CA.crt`，零登录/零付费）：
  - `GET /` → `200`（22745 bytes，含 `btn-video`/`combo-btn-model`/`video-pip`/齿轮路径 `19.4 15`，`Permissions-Policy: camera=(self), microphone=(self), geolocation=()`）
  - `GET /live.css` → `200`（29161 bytes）；`GET /live.js` → `200`（55894 bytes）
  - `POST /api/live/vision/frame`（匿名 + 同源 Origin）→ `401`
  - `POST /api/live/pc-bridge/exchange`（无效 Bearer）→ `401`
  - `GET /`（伪造 `Host: evil.test:18443`）→ `421`；`POST /api/login`（伪造 `Origin: https://evil.test`）→ `403`

## 断点与下一步

- `#113` 已全部上线 ECS，运行正常。
- 用户下一步：如电脑端运行着 `Amadeus-PC-Bridge.cmd`，按 `Ctrl+C` 重启一次以加载 Ollama 视觉探测与 embedding 过滤；浏览器按 `Ctrl+Shift+R` 强制刷新 `https://120.25.145.99:18443/` 体验新版深空星空、齿轮图标、自定义组合下拉菜单及视频通话功能。

## 追加优化：视觉画面可见性、清晰度、提示词消歧与旧桥接拦截（待确认是否热更 ECS）

- 排查结论：
  - 实测本机 `gemma4:12b-it-q4_K_M` 具备 `['completion', 'vision', 'audio', 'tools', 'thinking']`，且在 `kurisu-v5` 提示词下可准确识别 640×480 JPEG（q=0.72）合成测试图（`红底黄圆` 与 `绿色马克杯`）；ECS 日志显示 `live_override` 已含 `vision_frames` 与 `image_b64`。
  - 最可能未生效原因：未重启旧版 `Amadeus-PC-Bridge.cmd`（不会转发 `image_b64`），或前端抓拍/上传异常被静默吞掉。
- 改动：
  - `clients/live_ui/{index.html,live.css,live.js}`：抓拍参数升级为 **最大边 896px、JPEG 质量 0.85**（超 480 KiB 回退 0.72）；对话框新增可点击缩略图条 `#vision-snap-bar` 与大图弹窗 `#modal-snap`（显示分辨率、体积与「模型已接收 / 未附带到模型」）；抓拍/上传失败不再静默，直接显示错误提示。
  - `amadeus/web_daily_live.py`：附带图片时将 `kurisu-v5` 中的 `"无相机、工具、文件或联网检索权限。"` 替换为单张画面授权说明；新增隐私安全的字节数日志 `live_vision_staged` / `live_vision_consumed`。
  - `amadeus/web_pc_bridge.py` / `amadeus/web_live_providers.py`：`PCBridgeHub` 新增 `bridge_vision_ready`（旧桥接包未上报 `llm_vision_models` 时 `resolve_llm_vision()` 返回 `False`）；本地桥接完成 LLM 任务时输出 `bridge_job_ok kind=llm vision=... img_kb=...`。
  - 单测：`tests/test_web_daily_live.py` 新增普通 `/api/current76/new` + `PCBridgeHub` 视觉链路全流程校验（含 `sys_prompt` 消歧断言）；`tests/test_web_live_providers.py` 新增 `bridge_vision_ready` 拦截测试。
- 验证：
  - Windows：`python -B -X utf8 -m unittest -v tests.test_web_live_providers tests.test_web_daily_live tests.test_web_live_context` → **Ran 25 tests in 0.308s — OK (skipped=5)**；`python tools/check_docs.py` → OK；`git diff --check` → `0`。
  - WSL（非 root `irem`）：同组 25 项测试 → **Ran 25 tests in 11.735s — OK**（日志确认 `live_vision_staged` / `live_vision_consumed` 字节一致）。
- 边界：本追加优化已获用户确认并热更上线 ECS；未提交/推送 Git。
- ECS 热更验收（2026-12-23 01:15）：
  - 上传 `web_daily_live.py`、`web_live_providers.py`、`web_pc_bridge.py` 与 `live_ui/{index.html,live.css,live.js}` 至 `/opt/amadeus-daily79/live_override/`（无 BOM UTF-8 LF，`root:root 0644`），重启 `amadeus-daily79.service`。
  - `amadeus-daily79.service` 与 `amadeus-ip-edge.service` 均为 `active`；`journalctl` 正常启动 `https://127.0.0.1:18779/`。
  - 严格 TLS（`d:\Desktop\Amadeus-ECS-CA.crt`，零付费）：`GET /` → `200`（23636 bytes，含 `vision-snap-bar`/`modal-snap`）、`GET /live.css` → `200`（29967 bytes）、`GET /live.js` → `200`（58244 bytes，含 `maxEdge = 896`）、`POST /api/live/vision/frame`（匿名）→ `401`、`POST /api/live/pc-bridge/exchange`（无效令牌）→ `401`。

## 追加改进：电脑桥接 DPAPI 加密一键启动配置

- `amadeus/web_pc_bridge.py`：
  - 新增纯标准库 Windows DPAPI 加解密（`_dpapi_protect` / `_dpapi_unprotect`，绑定当前 Windows 账户，`CRYPTPROTECT_UI_FORBIDDEN=0x1`，显式 `argtypes`/`restype` 与 `LocalFree`）。
  - 交互输入完成后询问是否保存（默认 `Y`），将配置保存于**仓库外**用户本地目录（Windows：`%LOCALAPPDATA%\Amadeus\pc-bridge.json`，存 `token_dpapi_b64` 不存明文令牌；POSIX：`~/.config/amadeus/pc-bridge.json`，`0600` 权限）。
  - 后续双击 `Amadeus-PC-Bridge.cmd` 自动加载并直接启动；新增 `--reconfigure`、`--clear-saved`、`--no-saved`、`--config`。
- 单测：`tests/test_web_live_providers.py` 新增 `test_pc_bridge_saved_config_dpapi_roundtrip_and_clear`（验证密文不含明文令牌、二次启动零提示、`--reconfigure` 覆盖、`--clear-saved` 清除；所有测试使用临时目录不触碰真实配置）。
- 验证：
  - Windows：`python -B -X utf8 -m unittest -v tests.test_web_live_providers` → **Ran 11 tests in 0.341s — OK**；`cmd.exe /c "D:\Desktop\Project\Amadeus\Amadeus-PC-Bridge.cmd" --help` → `0`。
  - WSL（非 root `irem`）：同测试 → **Ran 11 tests in 0.360s — OK**。
  - `python tools/check_docs.py` → OK；`git diff --check` → `0`。
- 边界：无需热更 ECS（ECS 不运行 `web_pc_bridge.main()`）；未提交/推送 Git。
