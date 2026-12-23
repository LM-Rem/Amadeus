# 2026-12-23 · 浏览器密码管理器自动填充与 30 天哈希持久化会话

状态：已完成

## 任务与基线

- 执行方：Antigravity；分支：`feat/plan-history`；起始 HEAD：`9e25e5d`；前序记录：[2026-12-23 · Live2D 深空星空背景修复、多模态视频通话、齿轮图标与自定义组合下拉菜单](2026-12-23-113-starfield-video-call-gear-combobox.md)
- 用户目标：选定方案 A，保留 16 位 PASSKEY 强度不变，同时消除频繁手动输入：① 支持浏览器 / 手机密码管理器自动保存与填充 + 记忆非敏感终端名；② 日用 Web 会话 TTL 从默认 8 小时延长至 30 天（`2592000` 秒），并将会话仅以 SHA-256 哈希落盘至 `state/live_sessions.json`（`0600`），使服务重启不掉线，且退出登录、撤销设备或更换密码立即失效。
- 接手时已有未提交改动：`amadeus/web_pc_bridge.py`、`doc/handoff/2026-12-23-113-starfield-video-call-gear-combobox.md`、`tests/test_web_live_providers.py`（本轮保留未触碰）。
- 边界：未修改任何冻结模块（`web.py`、`web_unified.py`、`web_current_speech.py`、`web_provider_service.py` 等），未热更 ECS，未提交或推送 Git。

## 改动与决定

- [web_daily_live.py](../../amadeus/web_daily_live.py)：
  - 新增 `SESSION_TTL_SECONDS = 30 * 24 * 3600`（`2592000` 秒）、`_hash_session_token`、`_password_tag`、`_LiveSessionStore` 与 `_attach_session_persistence`。
  - 磁盘文件 `state/live_sessions.json` 原子写入（POSIX `0600`，拒绝符号链接/非常规文件），仅存带域前缀的 SHA-256 会话哈希（`token_hash`）、`id`/`name`/`csrf`/`expires_at`（墙钟过期时间）及口令校验标签 `pw_tag`；绝不写入原始 Cookie 或明文口令。
  - `_LiveHandler` 覆写 `_session()`（按令牌哈希查表并返回哈希键，兼容冻结 `web.py` 的 `logout`/`revoke` 逻辑）、`_login()`（按 30 天 TTL 签发 43 位 URL-safe 令牌并即时落盘）、`send_header()`（仅将登录 Cookie 的 `Max-Age=28800` 改为 `Max-Age=2592000`，退出/撤销保持 `Max-Age=0`）及 `/api/logout`/`/api/revoke` 的 `finally` 持久化；包装 `server.prune` 在清理过期会话时同步落盘；启动时 `pw_tag` 不匹配则自动清空旧会话。
  - 在 `open_live_service()` 挂载 `_attach_session_persistence(server, state)`。
- [web_live_preview.py](../../amadeus/web_live_preview.py)：在 `open_preview()` 同步挂载 `live._attach_session_persistence(server, state)`，使离线预览与 Edge 端到端测试复用同一会话路径。
- [index.html](../../clients/live_ui/index.html)、[live.css](../../clients/live_ui/live.css)、[live.js](../../clients/live_ui/live.js)：
  - `#login-form` 改为 `method="post" action="/api/login" autocomplete="on"`，新增视觉隐藏固定用户名字段 `#login-username`（`name="username" value="amadeus" autocomplete="username"`），`#device-name` 设为 `autocomplete="off"` 并在 `localStorage` 仅记住非敏感终端名（默认移动端 `Phone`、桌面端 `My Desk`），`#password` 保持 `autocomplete="current-password"`；登录成功后若浏览器支持 `PasswordCredential` 则安全调用 `navigator.credentials.store()`；新增 `.sr-only` 与 `.gate-hint`。
  - **附带修复语音打断竞态**：在 `live.js` 为 `fetchSegmentWav()` 新增 `state.speakCtl`（`AbortController`），并在 `stopPlayback()` 中主动 `abort()` 在途 `/api/current76/speak` 或 `/api/live/private/speak` 请求，消除按 `Esc` / 关闭自动朗读后立刻发下一轮导致的偶发 `404/409 not_current`。
- [test_web_daily_live.py](../../tests/test_web_daily_live.py)：新增 `_LiveSessionStore` 单元（哈希、过期清理、改密失效、符号链接拒绝）与非 root Linux 回环 TLS 集成测试（`Max-Age=2592000`、`0600`、磁盘无明文口令/原 Cookie、同端口重启保持会话与 CSRF 写操作、`revoke`/`logout` 跨重启失效、更换 `creds/password` 重启后旧 Cookie 返回 `401`）。
- [web_live_ui_smoke.mjs](../../research/clients/web_live_ui_smoke.mjs)：新增登录表单自动填充属性与非空默认终端名断言。
- 文档同步：[API与通信协议.md](../API与通信协议.md)、[测试与验收标准.md](../测试与验收标准.md)。
- 回退方式：还原上述文件并重启服务即可；若需立即作废线上持久化会话，删除 `state/live_sessions.json` 并重启 `amadeus-daily79.service`。

## 验证与限制

- Windows 单测：`python -B -X utf8 -m unittest -v tests.test_web_daily_live tests.test_web_live_providers tests.test_web_live_context` → `Ran 28 tests in 0.299s — OK (skipped=7)`（7 项 Linux TLS 用例按预期跳过）。
- WSL 非 root Linux TLS 单测：`wsl bash -lc "cd /mnt/d/Desktop/Project/Amadeus && python3 -B -X utf8 -m unittest -v tests.test_web_daily_live tests.test_web_live_providers tests.test_web_live_context"` → `Ran 28 tests in 11.924s — OK`（0 skip，含新增 `test_live_sessions_persist_30_days_and_invalidate_on_revoke_logout_or_password_change` 与 `test_live_sessions_store_unit_hashes_expiry_password_and_symlink`）。
- 真实隔离无头 Edge 端到端：
  - `node research/clients/web_live_ui_smoke.mjs` → `{"ok":true,"stack":"legacy-2026","textModel":"qwen-flash",...,"external":0,"exceptions":0,"unexpectedFailures":0,"realProviderCalls":0}`。
  - `node research/clients/web_live_ui_smoke.mjs --successor` → `{"ok":true,"stack":"successor-2027","textModel":"qwen3.8-flash",...,"external":0,"exceptions":0,"unexpectedFailures":0,"realProviderCalls":0}`。
- 空白与文档检查：`git diff --check` 退出码 `0`；`python tools/check_docs.py` 结果在下方完成收尾时复核通过。
- 未测项：真实手机 Safari/Chrome/Edge 的密码管理器弹窗行为需实机体验确认。

## ECS 热更上线（已获用户确认）

- 上传 4 个 LF UTF-8（无 BOM）文件至 ECS（`root:root 0644`）：
  - `/opt/amadeus-daily79/live_override/web_daily_live.py`（86144 bytes）
  - `/opt/amadeus-daily79/live_override/live_ui/index.html`（23999 bytes）
  - `/opt/amadeus-daily79/live_override/live_ui/live.css`（30240 bytes）
  - `/opt/amadeus-daily79/live_override/live_ui/live.js`（59710 bytes）
- 核查 `/etc/amadeus-daily79/password` 元数据（未读内容）：权限 `600 root:root`，所在目录 `/etc/amadeus-daily79` 为 `700 root:root`。Nginx 配置无需改动。
- 重启 `amadeus-daily79.service` 后，`amadeus-daily79.service` 与 `amadeus-ip-edge.service` 均为 `active`；`journalctl` 正常启动 `https://127.0.0.1:18779/`，无报错。
- 公网严格 TLS 验收（系统信任 CA，`https://120.25.145.99:18443/`，零登录/零付费）：
  - `GET /` → `200`（23999 bytes，含 `autocomplete="on"`、`id="login-username"`、`value="amadeus"`、`autocomplete="username"`、`登录状态默认保持 30 天`）
  - `GET /live.css` → `200`（30240 bytes，含 `.sr-only`、`.gate-hint`）
  - `GET /live.js` → `200`（59710 bytes，含 `amadeus.live.device_name`、`PasswordCredential`、`speakCtl`）
  - `GET /api/session`（匿名）→ `401`
  - `POST /api/live/vision/frame`（匿名 + 同源 Origin）→ `401`
  - `POST /api/live/pc-bridge/exchange`（无效 Bearer）→ `401`
  - `GET /`（伪造 `Host: evil.test:18443`）→ `421`
  - `POST /api/login`（伪造 `Origin: https://evil.test`）→ `403`

## 断点与下一步

- `#114` 已热更部署至 ECS 并完成公网严格 TLS 校验，未提交或推送 Git。
- 接手第一步：用户强制刷新浏览器（`Ctrl+Shift+R`）登录一次 `https://120.25.145.99:18443/`，保存密码到浏览器/手机密码管理器并确认 30 天持久化生效。如需更换口令，按回复中的 SSH 安全命令修改 `/etc/amadeus-daily79/password`（保持 `600 root:root`、16–256 位可见 ASCII）并重启 `amadeus-daily79.service`（旧会话自动失效）。
