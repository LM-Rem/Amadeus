# 2026-12-22 · 日用 Web 多轮记忆、私密会话、表情联动与次代模型双栈本地升级

状态：已完成

## 任务与基线

- 执行方：Antigravity；分支：`feat/plan-history`；起始 HEAD：`cbc0034`；前序记录：[109](2026-12-22-109-server-hosted-private-avatar.md)。
- 用户目标（`/goal`）：自行规划，高效推进项目开发，需用户介入时明确提出。
- 接手基线：工作区干净（`git status -sb` 仅 `## feat/plan-history`）。
- 范围与红线：全部改动均在本机离线与合成隔离回环 TLS 下完成；未 SSH/部署 ECS、未发起付费 API 调用、未读取真实密钥/口令/用户库、未提交或推送 Git；未修改任何冻结契约模块（`web_dashscope_text.py`、`web_current_speech.py`、`web_provider_service.py`、`web_unified.py`、`web_replica.py`、`deploy/https-edge/edge.py`、`clients/web/`、`clients/current76/`、`clients/avatar86/`）；未改变 `AMF1` 数据库表结构与 `application_id`。

## 改动与决定

- 新增 `amadeus/web_live_context.py`：
  - `parse_face()` 白名单表情解析（`neutral`/`smile`/`shy`/`surprise`）与 `_strip_bilingual_for_history()` 撤回跳过逻辑。
  - `build_live_context()`：复用 `amadeus/persona.py`（默认 `kurisu-v5`），在 `pair.lock`、`pair._vector()` 与只读事务回滚水位校验下读取最多 12 项未删有效日程（含原定/现定日期对比）与最多 6 轮未撤回普通对话历史；支持 `stateless` 模式完全跳过库读取。
  - `build_private_context()`：纯内存最多 4 轮临时上下文，零 SQLite 访问。
  - `query_memory_evidence()`：回滚水位校验下的只读日程与原文依据检索，已删除项不复现。
  - `TurnMetaStore`（有界 64 条）与 `PrivateTurnManager`（纯内存私密回合管理器，支持共享语音锁、单次同意、主动清空及退出/撤销/过期擦除）。
- 升级 `amadeus/web_daily_live.py`：
  - 兼容旧 `provider-policy.json`，新增可选字段 `stack`（`legacy-2026` 默认 / `successor-2027` 对应 `qwen3.8-flash` + `qwen-audio-3.1-tts-flash / longanhuan_v3.1`）、`contextMode`（`memory` 默认 / `stateless`）、`persona`（默认 `kurisu-v5`）。
  - `_LiveText` 支持多轮 `messages`、可选 `face` 解码与 `generate_ephemeral()` 纯内存私密回复；新增 `_LiveSuccessorSpeech` 复用 `web_qwen_audio31` SSE 编解码。
  - 新增严格直连回环、需登录/Origin/CSRF 的端点：`GET /api/live/status`、`POST /api/live/memory/query`、`POST /api/live/private/{new,show,speak,stop}`；`/api/current76/show` 在 `status=="done"` 时附加 `meta` 不污染存储正文；`/api/logout` 与 `/api/revoke` 立即清空对应私密内存回合。
- 升级 `clients/live_ui/{index.html,live.css,live.js}`：
  - 动态运行态遥测（模型、音色、上下文策略、人格版本）。
  - 顶栏锁形私密模式开关（`#btn-private`）、`#private-pill` 与紫色视觉边界；退出私密即清屏并调用 `{clear: true}`。
  - 角色弹窗新增“自动表情联动”（`#auto-face`，默认开启）；字幕头部新增可点击 `#context-pill`（直达记忆溯源标签页）。
  - `#modal-history` 升级为「对话记录 / 记忆溯源」双标签页，记录中同步显示日语原文，溯源中显示改期对比（`原定 → 现定`）与未撤回原文依据。
- 同步 `deploy/https-edge/ip_edge.py`（放行新 `/api/live/*` 路由）与 `deploy/https-edge/ECS-IP-DEPLOY.md`（补充第七节热更与可选策略清单）。
- 新增本机离线预览与 E2E 验证：
  - `amadeus/web_live_preview.py` + `Amadeus-Live-Preview.cmd`：跨平台回环 HTTPS 合成预览，自动检测并只读托管本机私有 `.av86` 角色包（绝不上传或入库）。
  - `research/clients/web_live_ui_smoke.mjs`：真实隔离 Edge 端到端烟测（支持 `--successor` 切换次代双栈）。
- 新增/扩展测试：`tests/test_web_live_context.py`、`tests/test_web_daily_live.py`、`tests/test_web_ip_edge.py`。
- 同步文档：`doc/API与通信协议.md`、`doc/测试与验收标准.md`、`doc/项目开发路线图.md`、`doc/adr/0026-备案前公网IP高位端口HTTPS接入.md`、`doc/handoff/README.md`（登记 `#110` 并修正 `#99`–`#102` 索引说明）。

## 验证与限制

- JS 语法检查：`node --check clients/live_ui/live.js`、`node --check clients/live_ui/stage.js`、`node --check research/clients/web_live_ui_smoke.mjs` 均通过。
- 真实隔离 Edge 端到端（含本机私有 `.av86` 与真实 Live2D Core 自动载入）：
  - `node research/clients/web_live_ui_smoke.mjs` → `{"ok":true,"stack":"legacy-2026","textModel":"qwen-flash","avatarLoaded":true,"agendaVersionsOk":true,"multiTurnMemoryOk":true,"autoFaceOk":true,"escStopOk":true,"provenanceAndDeletionOk":true,"privateIsolationOk":true,"external":0,"exceptions":0,"unexpectedFailures":0,"realProviderCalls":0}`
  - `node research/clients/web_live_ui_smoke.mjs --successor` → `{"ok":true,"stack":"successor-2027","textModel":"qwen3.8-flash","avatarLoaded":true,"agendaVersionsOk":true,"multiTurnMemoryOk":true,"autoFaceOk":true,"escStopOk":true,"provenanceAndDeletionOk":true,"privateIsolationOk":true,"external":0,"exceptions":0,"unexpectedFailures":0,"realProviderCalls":0}`
- Windows 专项：`python -B -X utf8 -m unittest -v tests.test_web_live_context tests.test_web_daily_live tests.test_web_ip_edge tests.test_web_https_edge` → **Ran 18 tests in 0.257s — OK (skipped=6)**。
- WSL 非 root Linux TLS 专项：`python3 -B -X utf8 -m unittest -v tests.test_web_live_context tests.test_web_daily_live tests.test_web_ip_edge tests.test_web_https_edge` → **Ran 18 tests in 12.028s — OK (skipped=3)**（含 `legacy-2026` 多轮记忆/日程/私密/无记忆与 `successor-2027` 端到端 SSE 解码实测）。
- Windows 全仓门禁：`python -B -X utf8 -m unittest discover -s tests -q` → **Ran 1215 tests in 250.940s — OK (skipped=44)**。
- 文档与格式检查：`python tools/check_docs.py`（487 份文档、66 项唯一决策、本地链接与 JSON 正常）、`git diff --check`、`git diff --cached --check` 均通过。
- 未测项与限制：
  - 未热更至线上 ECS（`120.25.145.99`），线上仍为 `#109` 版本；
  - 未发起真实 `qwen3.8-flash` / `qwen-audio-3.1-tts-flash` API 调用与账单对账；
  - `nginx` 联测 3 项因本机/WSL 未装 `nginx` 跳过；
  - 实体手机端真机长时验收、域名 ICP 备案切回 `443`、云↔电脑真实跨机双向同步与旧库迁移均未执行。

## 断点与下一步

- 本轮开发与全部离线/双平台/真实浏览器验证已完成，无运行中后台任务。
- 需用户决定/授权的下一步：
  1. 是否允许将 `#110` 热更部署至线上 ECS（`120.25.145.99:18443`），默认继续保持 `legacy-2026` + `contextMode: "memory"`（零迁移、兼容旧库）。
  2. 在 `2027-03-01` 模型下线前，是否授权在百炼控制台开通并单次实测 `qwen3.8-flash` 与 `qwen-audio-3.1-tts-flash / longanhuan_v3.1`，确认双语效果、音色听感与实际计费后再切换 `stack: "successor-2027"`。
  3. 域名 ICP 备案进度（获批后切换至 `edge.py` 正式 `443` 端口并关闭 `18443`）。
  4. 后续可继续本地推进：Web 端麦克风语音输入合入 `live_ui`、云↔电脑真实双向同步（`web_replica.py`）接入线上部署包。
