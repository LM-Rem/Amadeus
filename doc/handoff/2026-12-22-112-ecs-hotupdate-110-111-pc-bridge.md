# 2026-12-22 · ECS 热更部署 #110/#111 与 pc-bridge.token 配置

状态：已完成

## 任务与基线

- 执行方：Antigravity；分支：`feat/plan-history`；起始 HEAD：`cbc0034`；前序记录：[111](2026-12-22-111-starfield-asr-custom-pc-models-ui.md)。
- 用户授权：热更部署 `#110` + `#111` 至 ECS `120.25.145.99:18443`，并配置 `/etc/amadeus-daily79/pc-bridge.token`。
- 安全红线：全程未读取、打印或传输 `password`、`dashscope.key`、`pc-bridge.token` 及任何 TLS 私钥；未改动 `#85` verified slot 或 `cloud.db`；未触发付费 API 调用；未提交或推送 Git。

## 改动与决定

- `amadeus/web_daily_live.py`（两处生产级修复）：
  1. 新增 `_read_optional_bridge_token(creds)`，兼容本地 `0600/0400` 与 ECS systemd `LoadCredential`（`0440` + 精确 POSIX ACL），不修改冻结的 `web_provider_service.py`。
  2. 为 `LivePolicy` 补充 `@property def address(self): return self.ip`，修复真实 Linux 启动时 `profile.verify_resolver(p)` 读取 `profile.address` 的 `AttributeError`。
- ECS（`120.25.145.99`）热更：
  - 上传 `web_daily_live.py`、`web_live_context.py`、`web_live_providers.py`、`web_pc_bridge.py`、`web_qwen_audio31.py`、`persona.py`、`cards/`、`live_ui/` 至 `/opt/amadeus-daily79/live_override/`（`root:root`，目录 `0755`，文件 `0644`）。
  - 更新 `/opt/amadeus-daily79/live_entry.py`：先校验 `#85` verified slot，再将 `live_override` 插入 `amadeus.__path__` 首位后导入 `amadeus.web_daily_live`。
  - 在 ECS 生成 `/etc/amadeus-daily79/pc-bridge.token`（`root:root 0600`，43 字节随机 ASCII，全程未回显），并在 `/etc/systemd/system/amadeus-daily79.service.d/10-daily85.conf` 挂载 `LoadCredential=pc-bridge.token:/etc/amadeus-daily79/pc-bridge.token`。
  - 通过 `ip_edge.py` 渲染无 BOM UTF-8 LF 配置写入 `/opt/amadeus-ip-edge/nginx.conf`，`nginx -t` 通过，重启 `amadeus-daily79.service` 与 `amadeus-ip-edge.service`。
- 更新 `doc/项目开发路线图.md` 与 `doc/handoff/README.md`。

## 验证与限制

- Windows 专项与纯标准库导入检查：`python -B -X utf8 -m unittest -v tests.test_web_daily_live` → **Ran 6 tests — OK (skipped=4)**；`python -I -S -B` 导入 `web_live_context`、`web_live_providers`、`web_pc_bridge`、`web_qwen_audio31`、`persona` 通过（`STDLIB_ONLY_OK`）。
- WSL 非 root Linux TLS 专项：`python3 -B -X utf8 -m unittest -v tests.test_web_daily_live` → **Ran 6 tests in 10.348s — OK**。
- ECS 服务状态：`amadeus-daily79.service` 与 `amadeus-ip-edge.service` 均为 `active`；仅监听 `127.0.0.1:18779` 与 `0.0.0.0:18443`；`nginx -t` 通过；`journalctl` 正常输出 `https://127.0.0.1:18779/`。
- 公网严格 TLS 验收（`d:\Desktop\Amadeus-ECS-CA.crt`，零登录/零付费）：
  - `GET /` → `200`（含 `btn-menu`、`stars-sm`，`Permissions-Policy: camera=(), microphone=(self), geolocation=()`）
  - `GET /live.css` → `200`；`GET /live.js` → `200`
  - `GET /api/session`、`/api/live/status`、`/api/live/settings`、`/api/live-avatar-pack`、`/live-stage-frame` → 全部 `401`
  - `POST /api/live/pc-bridge/exchange`（无效 Bearer、无 Origin）→ **`401`**（确认 Nginx 放行且后端成功加载 `pc-bridge.token`）
  - `GET /`（伪造 `Host: evil.test:18443`）→ `421`；`POST /api/login`（伪造 `Origin: https://evil.test`）→ `403`
- 未测项与边界：本轮未代用户登录线上网页触发真实百炼付费调用或手机端实机测试；若后续在 ECS 启用非北京百炼的自定义云端厂商 API，仍需人工审核放宽 `20-egress85.conf` 出口限制。

## 断点与下一步

- `#110` + `#111` 与 `pc-bridge.token` 已全部热更上线，线上运行正常。
- 用户下一步：浏览器 `Ctrl+Shift+R` 刷新 `https://120.25.145.99:18443/` 体验新版星空圆形 UI、自动朗读、记忆溯源、私密模式与语音识别；如需接入家中电脑本地 Ollama/TTS/SenseVoice，本地执行 `ssh root@120.25.145.99 "cat /etc/amadeus-daily79/pc-bridge.token"` 取回令牌后填入 `Amadeus-PC-Bridge.cmd`。

## 追加修复：Windows `.cmd` 纯 ASCII + CRLF 与交互提示下沉

- 现象：用户运行 `Amadeus-PC-Bridge.cmd` 时，`cmd.exe` 因 UTF-8 中文 + LF 换行 + `chcp 65001` 导致字节偏移错乱，报 `'+'`/`'3):'`/`'CA'` 不是内部或外部命令及令牌读取乱码。
- 修复：
  - `Amadeus-PC-Bridge.cmd` 与 `Amadeus-Live-Preview.cmd` 改写为 100% 纯 ASCII + CRLF（对齐 `Amadeus-Daily99.cmd`），移除 `chcp 65001`，并优先使用 `.venv\Scripts\python.exe`（回退 `python`）。
  - `amadeus/web_pc_bridge.py` 新增 `--interactive` 与 `_resolve_cli_config()`：所有中文提示下沉到 Python，令牌改用 `getpass.getpass()` 隐藏输入，支持拖入带引号的 CA `.crt` 路径，校验 `https://`、令牌 ≥24 位与 CA 文件存在。
  - `amadeus/web_live_preview.py` 新增 `--interactive` 与 `_resolve_preview_password()`：临时口令改用 `getpass.getpass()` 隐藏输入并校验 ≥16 位。
  - `tests/test_web_live_providers.py` 新增纯 ASCII/CRLF 校验及 CLI 交互解析单测。

## 追加修复：多轮 JSON 历史格式冲突与双语解析加固（热更 ECS）

- 现象：用户在线上发送消息提示「本轮回复未完成；可检查网络或「设置」中的模型配置。」；ECS `journalctl` 连续记录 `live_text_parse_error type=ValueError has_err=False model_match=True finish=stop pair_err=ValueError`。
- 根因：
  1. `amadeus/web_live_context.py` 在多轮记忆/私密上下文里将历史 `assistant` 消息注入为纯中文文本，与 `response_format: {"type": "json_object"}` 冲突，易导致 `qwen-flash` 输出格式漂移。
  2. `amadeus/web_daily_live.py` 的 `_decode_bilingual_payload()` / `_normalize_bilingual()` 对 Markdown 代码围栏、单键包装 dict、句子列表 `list[str]`、`zh` 内混入假名（如 `アマデウス`）及截断导致的未闭合括号过于脆弱。
  3. 原错误日志未记录隐私安全的结构化原因与字段特征，`generate_ephemeral()` 亦未打印解析诊断。
- 修复与热更：
  - `amadeus/web_live_context.py`：更新 `_JSON_SPEC`（明确禁止 `zh` 混入假名、限定 1–3 句简洁对齐与一致数字）；新增 `_split_bilingual_for_history()`；`build_live_context()` 与 `build_private_context()` 的历史 `assistant` 消息统一序列化为 `{"ja": ..., "zh": ...}` JSON（`query_memory_evidence()` 仍返回纯 `assistant_zh`）。
  - `amadeus/web_daily_live.py`：新增 `_strip_json_fences()`、`_extract_bilingual_fields()`、`_sanitize_zh_kana()`、`_strip_brackets()`、`_try_merge_align()`，加固 `_flatten_sentence()` 与 `_normalize_bilingual()`；新增零内容泄露的 `_format_parse_diag()` 并在 `_answer()` 与 `generate_ephemeral()` 中统一输出。
  - `amadeus/web_live_providers.py`：`call_openai_chat()` 复用 `live._extract_bilingual_fields()`。
  - 新增单测：`tests/test_web_daily_live.py`（假名净化、括号截断、围栏/列表/包装 dict、零泄露诊断）与 `tests/test_web_live_context.py`（历史 JSON 格式校验）。
  - 已热更 3 个文件至 ECS `/opt/amadeus-daily79/live_override/`（无 BOM UTF-8 LF，`root:root 0644`），重启 `amadeus-daily79.service`。
- 验证：
  - Windows：`python -B -X utf8 -m unittest -v tests.test_web_daily_live tests.test_web_live_context tests.test_web_live_providers` → **Ran 21 tests — OK (skipped=4)**；纯标准库导入 `STDLIB_OK`；`python tools/check_docs.py` → `489 documents, 66 unique decisions, local links and JSON OK`；`git diff --check` → `0`。
  - WSL（非 root `irem`）：同组 21 个测试 → **Ran 21 tests in 10.797s — OK**。
  - ECS：`amadeus-daily79.service` 与 `amadeus-ip-edge.service` 均为 `active`，`journalctl` 正常启动 `https://127.0.0.1:18779/`；公网严格 TLS（零付费）`GET /` → `200`（19402 bytes）、`POST /api/live/pc-bridge/exchange`（无效令牌）→ `401`。
  - 未测项：本轮未代用户登录线上网页发送真实付费对话；请用户重新发消息实测（如仍异常，`journalctl` 将输出隐私安全的结构化字段诊断 `reason/keys/ja_kana/zh_han/zh_kana/num_eq`）。

## 追加修复：本机 Kurisu TTS 调用错误、分句、缓存与重试体验（热更 ECS）

- 现象：用户文本回复已恢复正常，但语音播放提示「语音播放未完成；可点击段号重试。」（`live_settings.json` 中 TTS 为 `pc_local / kurisu`）。
- 根因：
  1. `amadeus/web_pc_bridge.py` 的 `LocalPCExecutor.run_tts()` 错误调用了不存在的 `LocalKurisu.synthesize(ja, cancel_event)`（实际方法为 `LocalKurisu.generate(text, ticket)`），且未按 `LocalKurisu.generate()` 的 90 字上限分句、未处理取消返回 `None`。
  2. `executor.catalog()` 在每次 `0.5s` 轮询都探测 `127.0.0.1:11434`，未启动 Ollama 时会拖慢轮询甚至接近 `PCBridgeHub` 8s TTL；工作线程异常也未在本地终端输出。
  3. `PCBridgeHub.run_tts()` 超时 30s 对冷启动 OpenVINO 偏紧；`_DynamicLiveSpeech.synthesize()` 未记录隐私安全的失败日志；`clients/live_ui/live.js` 在请求成功前就标 `p.used = true`，导致失败后无法点击段号重试。
- 修复与热更：
  - `amadeus/web_pc_bridge.py`：改为调用 `eng.generate(chunk, cancel_event)` 并新增 `_split_kurisu_chunks(text, limit=88)`（兼容无 `numpy` 纯标准库环境拼接，有 `numpy` 时向量化转 PCM16）；`catalog()` 增加 10s TTL 缓存（启动传 `refresh=True`）；`run_llm()` 复用 `live._extract_bilingual_fields()`；`PCBridgeHub.run_tts()` 超时调至 `42.0s`；本地 `run_job()` 输出 `bridge_job_ok` / `bridge_job_error`。
  - `amadeus/web_daily_live.py`：`_DynamicLiveSpeech.synthesize()` 捕获非默认供应商异常时输出隐私安全日志 `live_tts_override_error`。
  - `clients/live_ui/live.js`：将 `p.used = true` 后移至 `blob.size > 0` 成功之后以支持失败重试；`503` / `pc_offline` 给出明确提示。
  - 新增单测：`tests/test_web_live_providers.py`（`_split_kurisu_chunks` + `LocalKurisu.generate` 分句调用 + `catalog()` TTL 缓存）。
  - 已热更 `web_pc_bridge.py`、`web_daily_live.py` 与 `live_ui/live.js` 至 ECS `/opt/amadeus-daily79/live_override/`（无 BOM UTF-8 LF，`root:root 0644`），重启 `amadeus-daily79.service`。
- 验证：
  - 本机真实离线模型（`.venv`）：`LocalPCExecutor().run_tts("kurisu", "こんにちは、テストよ。", Event())` → **REAL_KURISU_WAV_OK bytes=99884 elapsed=9.51s**。
  - Windows：`python -B -X utf8 -m unittest -v tests.test_web_live_providers tests.test_web_daily_live tests.test_web_live_context` → **Ran 23 tests — OK (skipped=4)**。
  - WSL（非 root `irem`）：同组 23 个测试 → **Ran 23 tests in 10.724s — OK**（途中捕获并修复了无 `numpy` 环境的多段拼接兼容问题）。
  - ECS：`amadeus-daily79.service` 与 `amadeus-ip-edge.service` 均为 `active`，`journalctl` 正常启动 `https://127.0.0.1:18779/`；公网严格 TLS `GET /live.js` → `200`、`POST /api/live/pc-bridge/exchange`（无效令牌）→ `401`。
  - 用户需重启本地 `Amadeus-PC-Bridge.cmd`（`Ctrl+C` 后重新运行）并 `Ctrl+Shift+R` 强制刷新网页后体验。
