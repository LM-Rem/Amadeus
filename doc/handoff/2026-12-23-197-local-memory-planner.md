# 2026-12-23 · 本机模型记忆计划桥 #197

状态：已完成

## 任务与基线

- Dot 子代理，feat/plan-history，HEAD cb2dc4a，续 [#195](2026-12-23-195-model-memory-agent.md)。保留现有未提交修改，尤其是现有 QQ 双语/媒体桥。
- 给已授权本机普通轮次一次独立计划调用；无历史、无附件、无云端回退及执行权限。

## 改动与决定

- `amadeus/web_memory_plan.py` 固定计划提示、长度/字段/类别/逐字引用校验。输出恒为 `{queries:[…],remember:null|{category,quote}}`，最多 2 个 64 字查询＋1 条 160 字建议；未知字段、工具/路径、捏造引文或重复 JSON 键均不生成有效计划。计划不代表记忆事实或读取权；没有文件、网络或数据库操作。
- `amadeus/web_pc_bridge.py` 的 `PCBridgeHub/LocalPCExecutor.run_memory_plan(model,prompt,cancel_event)`：新独立 job 只有已选模型与本轮最多 2000 字普通消息，不复用 QQ/聊天生成、不传历史或工具。PC 侧只对 127.0.0.1 发一次同步 Ollama /api/chat；无重试、无云切换。开始前/收回时核对取消，未知/错误/过期能力均给空计划。同步本机 socket 可能在超时前等待返回，过期响应不会变成计划。
- v1 普通 polling 保持原协议；新 hub 明确说明可接收规划模型列表后，新 PC 才发送 `memory_plan_models`。已协商模型要求 tags 的本地 GGUF、合理文件大小和 digest，show 的模型元数据，不接受远程别名、疑似云模型、嵌入模型或缓存过期。既有发现流程承担能力核对，不在规划时追加元数据请求。hub 交付前后都校验；排队后换旧节点也不透露 prompt。
- 请上层 #198 严格限定本人已启用的普通本机轮、禁止私密/云端，消费前后复核授权、来源和修订。桥不判断账户/会话私密真值，不替代这层控制。关闭上层开关即回退到原对话；程序不写历史、不启动真实模型。其它未提交工作保留，未提交/推送。

## 验证与限制

- Windows 与 WSL 各 **48/48**（`python -B -X utf8 -m unittest -q tests.test_web_memory_plan197 tests.test_qq_bridge_intent177 tests.test_pc_offline_dialogue tests.test_pc_local_speech tests.test_web_voice tests.test_qq_voice_synthesis174`）。其中新增 10 项覆盖完整 v1 派工及 PC 执行入口、单次 loopback 请求、模型重命名/换桥/过期、取消、无路径/指令能力以及防止虚构证据。其余 38 项对既有 PC/QQ/语音回归。`git diff --check -- amadeus/web_pc_bridge.py` 通过。
- Ollama 返回完全为合成，未测实际所装模型能否返回合格 JSON 或能否识别本机权重；无法确证本地模型身份时保守不启用。未连接 QQ、在线模型、ECS 或操作人真实数据、未部署。整仓/索引由主控统一校验。

## 断点与下一步

- 已向 #198 和主控交付接口。候选需同步包含 `amadeus/web_memory_plan.py` 及新版桥，随后用服务端完整普通轮次验明计划→授权检索/待确认建议与来源约束；不得将本机合成验收宣称为实际模型或部署成功。
