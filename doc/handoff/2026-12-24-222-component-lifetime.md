# 2026-12-24 · 分量协议长期强度、回忆与工作摘要 #222

状态：已完成

## 任务与基线

- Dot 子代理，feat/plan-history，HEAD cb2dc4a。承接 [#214](2026-12-23-214-lifetime-cognition.md)、[#219](2026-12-24-219-cognition-projection.md)、[#217](2026-12-24-217-component-store.md)，并与 #218/#225/#228 接线。
- 保留现有未提交及待冻结源。本轮只新增 amadeus/web_component_lifetime.py、tests/test_web_component_lifetime222.py 和本交接。真实数据、付费、外部消息和正式迁移均不动。

## 改动与决定

- ComponentLifetime(store,clock_ms=...)：新 s5 分量协议的可复现时间衰减和工作摘要候选，依据 #219 有效、已审核 grant，精确实际用户/助手类别和渠道。原始事件 recorded_ms 是记忆年龄基线；类别半衰期及重要度因子沿用 #214。自然淡忘用于排序/主动资格，显式回忆仍可找到有证但陈旧的原话；不会硬删除原对话。未完成的已审核角色承诺保留强度下限，但不代表履约。
- 机主可信入口 set_policy(grant,importance=normal|important,proactive=...,allowed=...) 产生持久 claim 权限分量。权限替换先撤旧分量；任何真正依赖旧许可的子答复也失效。双端并发策略不扩大准入：冲突时 core/proactive 都拒绝，直到机主明确撤旧重设。无显式授权时默认不主动；主动必须主题匹配且过强度阈值，问候不触发、无证回忆弃答。已确认完成的角色承诺不会主动/工作跟进。
- confirm(grant,proof:Ref,allowed=...) 仅认可另一份更新的真实用户原文的精确显式确认；助手复述、普通重复、读过/检索不能提高强度。确认 claim 引用批准 grant 与实际用户源；最后有效的确认原话时间参与强度。用于排序的确认 marker 和原话 Ref 都进入本次依赖，撤回确认会使相应派生回答失效，强度回到剩余证据而不是复活旧值。两端同源与同一评估时间得同一选择（本地库修订号可以不同）。
- select(query,purpose=explicit|core|work|proactive,budget=TokenBudget,available_tokens=...,stream=...,allowed=...,private=False,proactive_allowed=False,exclude=...,max_groups=6,max_refs=31) 交给宿主整行 groups: line,refs,source,强度及必要 grant 或 summary；同时返回 content、实际消息成本、revision、整体 refs。核心只选明示 important 且有强度者；主动只允许明确启用且相关；显式依据真实来源可找旧；work 可选已退窗工作原话及仍有效审核记忆。完整行预算不够便跳过，而非截断或漏掉用于选择的证明。freeze(query,**options) 在同一 store 锁内重新选择和冻结，无接受旧调用者序列化报告的接口；#218 也可以合并组 refs 与其它普通上下文共同冻结。
- observe_window(actual_pairs_or_user_refs,committed_user=...,committed_answer=...,stream=...,allowed=...) 只在已真正提交的新本机 user/assistant 成对记录之后接受实际短窗口；必须逐对存在于该答复真实直接输入，不猜测 RAG/历史截断。#219 须先执行；允许其后附加候选标注，再登记 windows。首窗只建基线。观察窗口保存固定类型及 Ref，完全不复制对话正文；新工作摘要依真实以前/现在两份选窗回执与确实移出的用户原话三条直接边，验证原文中的完整明确“决定/结论/待办/未决问题/下一步/当前进度”单行、位置和哈希。保留不可变历史回执，最新回执或任何源撤回使派生工作摘要失效而不回退误造；回到短窗去重。工作摘要优先最近、最多回查64项、有14天候选工作年龄上限，过期回到原始 RAG，不是删除依据。通道仅表示工作窗口所在入口，不把它误当发言渠道，原话渠道不可证明仍为 unknown。
- 为 #228 提供 recent_departures(stream=...,committed_answer=...,allowed=...)，同入口最新两个实际窗口仍合法、当前实际提交匹配时才返回 windows 两回执和 departed 完整 user/assistant Ref pairs；当前对话不匹配、最新失效或相邻证据有歧义直接空。后续选择模型可在这两份回执和真实分量冻结下只挑原文片段，不由模型自行声称记忆来源。这一轮没有额外模型调用。

## 验证与限制

- Windows 与 WSL 各 **30/30**（#222 专属8项、#219 与当时新版 #217 共22项），合成真实双端 SQLite。运行：
  `python -B -X utf8 -m unittest -q tests.test_web_component_lifetime222 tests.test_web_cognition_projection219 tests.test_web_memory_component217`。
- 最后增加 #228 的真实离窗桥及断言后，#222 独有 **8/8** 再次在 Windows 与 WSL 都通过。覆盖陈旧显式回忆/安静主动、人类来源确认强度、角色承诺保持/关闭及不混同履约、权限替换、双端冲突、真实依赖转移、冻结/撤回/重建/旧包、真实窗口移出与回入去重、最新快照失效拒绝误造、预算过小全句拒绝、私密、持久工作年龄上限及源桥。
- 只是新协议候选测试，不是产品真实长期会话或部署。拒绝/撤回会沿工作快照的真实输入依赖保守传播，原始独立用户分量仍可按需搜索。标记型工作提取只覆盖明确句式，不声称自然语言自动概括；#228 是可另行开启的本机选择扩展。核心/确认/策略有界目录仍采用安全上限（2,048）；全寿命规模和索引水位需后续验证，窗口快照每次提交可能增加事件开销。真实 tokenizer、ECS 常驻性能与多月真实记忆体验未测。
- 依赖 #217 单权威写者、外层真实认证和独立 floor，不接受模型调用审核接口。撤回与新数据写入不能自动回退旧版本；普通/私密授权分离不变。#218/#225 仍须将实际所用 refs 同一冻结票并接入；未改变正式 AMF1、#214/#219 旧候选或现网。

## 断点与下一步

- #222 候选完成。主控/运行时接手时重跑本交接命令，以 groups.line 及其实际 refs 合入统一上下文；禁止从评分/摘要拷贝无源字符串；#228 可用 recent_departures 验证真实退窗后才安排经授权的本机摘要选择。
- 后台机主策略/确认动作及真实主流程、正式新协议迁移、长期压力与人工试用仍需继续；无真实数据或付费请求。
