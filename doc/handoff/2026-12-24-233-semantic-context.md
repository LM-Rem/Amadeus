# 2026-12-24 · 本机语义候选实际上下文 #233

状态：已完成

## 任务与基线

- Dot 子代理，feat/plan-history，HEAD cb2dc4a；接续 #218/#229。主控确认 #231 已双平台同摘要冻结，#232 adapter 子代理确认不修改运行时；不覆盖其并发工作或先前冻结包。
- 默认仍用词法。可信本机正常会话、匹配索引的显式语义配置、同一轮额外 semantic-only opt-in 才可纳入精确有据原文；相似度永不自动代表事实。无真实模型、生产数据、远端服务或付费操作。

## 改动与决定

- 定点修改 amadeus/web_component_evidence_reply.py，新增 tests/test_web_semantic_context233.py。构造可选 semantic 必须同一 ComponentStore 和 #223 索引实例；默认 None。#232 日用 adapter 调用不传本轮参数时不改变其原行为（不进行嵌入请求，也不返回新增状态）。
- build_semantic(access,batch,cancel) 是单独的可信宿主明确维护动作，与生成串行，有界 #229；不在正常聊天中自动建向量。外层 LocalAccess gate 已持有时，内部封闭调用避免重复占用非重入身份/路由锁。退出、关闭、失去许可、切入私密或异常均清可选向量投影。
- generate(...,semantic_only_opt_in=False)，仅显式布尔 True 才调用可信配置的 #229 并允许相关候选纳入同一五项/Token/直接来源预算。默认未注册或未提交该参数仍词法；配置但本机 embedding 不可用立即保留词法，未增加模型或远端重试。所谓「语义候选」与普通原词命中分开标注，不允许把邻近向量当确定事实；系统要求核对主体、原话时间、否定、歧义与实际问题，否则明确没有可靠依据。未选入的 Ref 不保存为直接来源；实际入模的 candidate 文本从当前权威 Ref 重新读取，不信任调用者提供文本。
- 原词和语义候选均附「记录日期（非事件发生日期）」、记录时区、来源节点。以 Component.recorded_ms 转换 Asia/Shanghai 时区，仅说明历史记录时间，不假定所述事件发生于该日；旧环境时区资料缺失的现代时间才使用标明的 UTC+08:00，过早记录保留明确 UTC。验证跨UTC午夜的历史样例显示中国时间下一日。
- 最终实际选中 Ref 全部同修订 freeze，dispatch 后原生 append_turn 再逐源验证。原始旧候选撤回传递到新 assistant 回答，独立新用户原话不丢；两端重建/真实业务版本未变。对于错误高相似邻居，保护来自可信原话、谨慎提示及可撤回来源，不宣称能机械证明语义蕴含，也不把模拟 LLM 遵守提示当实际模型服从保证。

## 验证与限制

- Windows/WSL 各48/48，包括本轮6项及 #229/#223/#217/#218 联合回归。真实临时 localhost 假 embedding 请求→实际 ComponentEvidenceReply 本机合成模型输入→同修订 native SQLite 提交；非真实模型。普通默认路径无 embedding 请求，opt-in 日文查询真正入模旧中文原话，2024-12-31 16:30Z 真实合成源记录呈现 Asia/Shanghai 2025-01-01，同轮实际 direct Ref 持久化。
- 跨端撤回后两个独立节点的依赖答复失效而本轮用户提问保持；模拟生成已取输入、另一端随后撤回并同步，提交拒绝且不存在新用户/assistant op。精确词面继续标 raw，候选独立标 semantic_candidate；语义故意误邻居、未提过对象、歧义、否定原句由明确编程的合成生成器谨慎弃答，未声称真实语义/自然对话准确率。真实 HTTP 503 保留词法，失去授权无后续 embedding 请求；非重入 guard 没有二次锁死。
- 命令：python -B -X utf8 -m unittest -q tests.test_web_semantic_context233 tests.test_web_memory_semantic229 tests.test_web_memory_component_index223 tests.test_web_memory_component217 tests.test_web_component_evidence_reply218。无实际 embedding/LLM、外部请求、付费或生产库操作；整仓与新候选冻结由主控另行统筹。

## 断点与下一步

- #231 冻结包保持原样；后续要冻结或验收新候选须重新双平台构建。#232 运行适配默认仍关闭语义支持，如需日用显式启用必须另获用户授权并验证本机驻留的具体 embedding、真实中日语料/负例、推理延迟及预算。
- 未宣称真实语言模型对相似候选的事实核对已通过。
