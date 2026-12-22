# 2026-12-22 · 新一代日语 TTS 回环传输与账本

状态：已完成

## 任务与基线

- Dot 子代理；`feat/plan-history@ba7fe80`，开工 277 项工作区修改、暂存 0 项。读仓库维护要求、现行[迁移方案](../日语角色音色选择.md)、[#93 新协议](2026-12-22-93-qwen-audio31-fixture.md)、[#94 价卡](2026-12-22-94-successor-token-pricing.md)。保持旧代码、旧测试和冻结 #85 包原状。
- 目标为可注入受控传输的真实 TLS 回环测试；默认完全离线。不读凭据、用户录音或部署目录，不发供应商请求，不用旧按字符账本。

## 改动与决定

- [操作与结果表](../新语音回环与费用交付.md)。新增 `amadeus/web_successor_loopback.py`、`amadeus/web_successor_voice.py` 与 `tests/test_web_successor_voice.py`；#98 复用同一回环传输。只接受经过验证的一次性回环 TLS、固定合成工作空间和模型路径，无凭据、无外网开关、无重试。真实服务和 #85 包未改动。
- [#93 终止帧协议](2026-12-22-93-qwen-audio31-fixture.md)和 [#94 同单位费率](2026-12-22-94-successor-token-pricing.md)的结果提交给真实 [#97 新账本](2026-12-22-97-successor-budget.md)。准入先于连线；安全停止后不会把未知账单算零。已结算才取消则留原价、不返音频；有效的过量回执如实入账并暂停。没有使用旧 #87 账本为新接口直接计次。
- 共享传输文件 SHA256 `b88cc3ef8e9a8b3b9dbc3d0b70a22430b2d67e308c77d882bc34338f80848556`；音色入口 `08ed26b79dd834b6d725c0cd2469d84ec9532c46556dfc37c761ffb46b01eade`。

## 验证与限制

- Windows、WSL 的 `python -B -X utf8 -m amadeus.web_successor_voice --check` 均显示默认关闭，零请求。`python -B -X utf8 -m unittest -q tests.test_web_successor_voice tests.test_web_qwen_audio31 tests.test_web_successor_pricing` 双平台各 **27/27**（本轮 8 项）。真实 TLS、HTTP 分块与实际临时 SQLite：单次合成 WAV 的精确字节/24kHz、11 输入+30 输出 token 重开库仍计 376500 纳元；取消前/中/结算后三个时点、超时、重按、冲突/截断、错误内容类型、重定向、错证书、过量与重开后两路依然阻断。真实供应商请求 0，实际费用 0。473 份文档及 66 项需求决策、链接与 JSON 通过，diff 空白检查通过。
- 无真实账户、密钥、上传、音质试听、移动网或服务器验证，不主张已经具备公网运行资格。仅在 #97 审核有效期和匹配合成工作空间下运行夹具。未新增产线 HTTP transport；本地纳元属原价而非实际结算金额。

## 断点与下一步

- 回环语音这一段完成，无后台工作、无用户待操作。下一步可把候选语音装入同一回环网页，验证逐段明确授权、播放排队、打断与共享文字账本的完整交互；后续另有授权才可开启真实探针，不能沿用旧模型授权或改地址直接对外。

