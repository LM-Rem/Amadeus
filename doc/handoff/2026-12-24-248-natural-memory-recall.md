# 2026-12-24 · 自然记忆召回与可选驻留规划 #248

状态：已完成

## 任务与基线

Dot 子代理接续 #218/#229/#243、冻结 #244。与 #245 持久可信启动及 #246 日用感知接线协调。不改冻结、付费 current-only、生产库、现网。

## 改动与决定

- amadeus/web_component_recall_strategy.py：中文/日文明确意图、最多两个有界原话词组；支持自然无前缀和旧明确回忆前缀，排除泛问候、假设/转述、否定与当前执行请求。默认 user/agenda，只有明确助手过去表达才查 assistant，不能认作已经履行。
- amadeus/web_component_resident_planner.py：默认关闭，可由可信宿主选定本机驻留模型开启。仅接受明确的 LoopbackModel 和 ComponentPresentedLoopbackModel 及精确底层 LocalDialogueBackend，规划前后验证同一权重摘要，不加载模型、不使用任意继承类、PC 桥尚无精确权重工人收据故拒绝。当前输入有界额外规划；没有历史资料原文进入查询规划器。
- amadeus/web_component_evidence_reply.py：Web/PC/QQ 原生 s5 共享自然召回；泛问候仍保留近期连续性和稳定重要 core，但不自动挖旧具体经历/工作摘要，不增加 planner 调用。普通模型候选写入只接受确切原话，事实依然待审核；所有实际来源同预算且同修订冻结，撤回拒绝；既有窄自动规则保留。
- amadeus/web_component_daily.py / web_component_persistent_host.py：新增可信构造参数 memory_planner_models，逐后端选择；合成 fixture 拒绝实际配置；普通 HTTP 无开启入口，既有语音感知参数保留。
- tests/test_web_component_recall248.py 及既有 #218 问候行为专项更新。说明见 doc/s5自然回忆与可信本机规划.md。

## 验证与限制

- Windows/WSL：自然策略 + #218 + #231 真实路径专项，各 19/19。
- Windows/WSL：自然策略 + #232 + #245 日用及持久宿主，各 25/25，包含实际 HTTPS 普通对话无需特殊前缀回忆现定日程的合成检验。
- 最终新增真实表现适配器/任意继承与桥拒绝：Windows/WSL 工厂专项，各 2/2。三组可能重叠，不相加。
- Web/PC/QQ 同路径自然召回、真实角色归属及撤回后不再检索；泛问候 0 额外 planner，稳定 core 与近期仍可用。所有模型都是合成回环，未读取生产数据、未启用模型、未调用真实 provider 或发布冻结产物。

## 断点与下一步

本轮完成，源码稳定交主控冻结。独立的下一步为工作摘要在真实滚动短窗后的可选本机宿主编排 #253；默认保持零额外规划请求。实际日用需要可信宿主按具体本机权重显式开关，再完成严格真实模型质量/性能验收。旧桥和云语义边界不能因接入此功能而扩大。共享索引交主控。
