# 2026-12-22 · 新语音账本的当前回答单段与整轮接入

状态：已完成

## 任务与基线

- feat/plan-history@ba7fe80，开工时 13 个已跟踪改动、283 个未跟踪项，索引空。保留他人修改，不改历史包。
- 继承 [#95 整轮](2026-12-22-95-turn-reading.md)、[#96 新语音](2026-12-22-96-successor-voice-loopback.md)、[#97 AMS2](2026-12-22-97-successor-budget.md)、[#98 同页新文字](2026-12-22-98-successor-text-admission.md)。

## 改动与决定

- 新运行模块 `amadeus/web_successor_read99.py`（SHA-256 `001b0fb6763522bac370e56dfaf765373d59e3b774e80819502572e091f5a081`），在 #98 + 可选 #86 之后调用 `mount(server,voice=...,ledger=...)`。只接受同一回环 TLS 传输、同一 AMS2 账本、已配置的文字与语音替身，不能绕回旧语音或从浏览器登记。原入口不变。
- 登录后在 `/current76` 输入新问题，拿到完整双语答复后，手动选一个日语段，或核对所有分段与整体估算后授权仅本轮。不发送中文/旧历史；报价时不预生成。按上一段已结算才可缩短下一段等待，沿用单播放器、一段预取和 Esc/撤权停止，不重复已播段；保留 #86 播放事件。
- 日语为 `qwen-audio-3.1-tts-flash / longanhuan_v3.1` 的**协议替身**，不是实际音色。演练每段按假设的 256 输入 + 600 输出 token 估算 ¥0.007584；三段 ¥0.022752。这个数字不是实际收费上限。真实协议的账目只认同次最终回执的输入/输出 token，不拿字符数或音频时长代替。收据残缺/撤回后不返回音频，未决停止两种请求，无自动重试。
- 新测试 `tests/test_web_successor_read99.py`。复用 #95 的 `amadeus/web_turn_reading.py` 与 `clients/turn95/{panel.html,turn.js}`，其源未改。不收集素材/Key。

## 验证与限制

- Windows：`python -B -X utf8 -m unittest -q tests.test_web_successor_read99 tests.test_web_successor_voice`，11/11；WSL Ubuntu 26.04：`python3 -B -X utf8 -m unittest -q tests.test_web_successor_read99 tests.test_web_successor_text`，7/7。
- 双回环 TLS（浏览器协议客户端 → 登录服务 → 本机模拟供应商）：同页单段 + 新回答整轮三段，持久账本 2 笔文字、4 笔语音、0 未决；旧替身账本语音仍 0。每笔只含相应日语。过期游标、跨账号、旧同意、错误金额/费档、伪造正文、不同传输对象被拒。
- 供应商回执截断、传输中撤会话：无 WAV/下一游标，待对账 1，不再接受下一段/后续文字；未打额外计量请求。文档检查 479 份、66 项决策通过，git diff --check 无空白错误。

## 断点与下一步

- 总包 #99 纳入上述模块并核对固定摘要；浏览器同窗角色/播放联测由 #102 单独记录。本轮没有真模型、账单、声卡听感、公网或真实部署证据。若切换为真实服务，需另行授权、核价、处理未决与单独验收；本挂载只接受本机替身，不能拿它直接启用真实调用。
