# 2026-12-24 · 后置认知提取与分量投影 #219

状态：已完成

## 任务与基线

- Dot 子代理，feat/plan-history，HEAD cb2dc4a。承接 [#214](2026-12-23-214-lifetime-cognition.md) 与 [#213](2026-12-23-213-amf2-runtime.md)，并行 [#217](2026-12-24-217-component-store.md)/#218。主控登记索引。
- 保留未提交工作、#216 冻结输入和旧模块；新增独立候选模块和纯合成测试。
- 只从已提交真实来源提取有界候选，区分表达、已送达和已执行；待审核；有据、去重、撤回，不调用真实模型、不额外付费、不部署。

## 改动与决定

- amadeus/web_cognition_projection.py、tests/test_web_cognition_projection219.py。缺省无需额外模型调用，使用窄规则识别明确长期爱好、完整用户自述、共同经历，以及角色日中实际输出中的逐字观点、承诺。可接受可信本机宿主附带的严格 JSON（user/assistant 每角色最多一条，category+quote）；不能传入授权/审核、渠道、来源、执行状态。非逐字、引用、假设、敏感信息、一次请求/否定/截去否定等不自动升格，宁可不提议；短语受限于可审验的完整语句和有限句式。
- 旧 #214 只增独立 CognitionProjection.after_commit 适配；使用原生用户正文和实际已提交双语答复、本机已证明入口及既有 review API。重复不强化；否定旧爱好产生需人工确认的修正提示，不把否定变为正事实。正式 AMF1 和 #214 冻结代码未改；旧修正提示不在旧库独立持久化。
- #217 新分量：ComponentCognition(store).after_commit(user_ref,assistant_ref,stream=...,allowed=...,private=False,model_proposals=None,auto_enabled=False)；只限已提交原生本机最新真实两分量、宿主认证渠道，旧轮不得补造渠道；重复调用只报告重复。每个角色最多生成一项新提议，默认 pending。仅显式开启既有 #214 极窄低风险规则才自动授权，且不可替代实际冲突决策。
- 认知提议和审核 grant 均为 #217 的 claim 分量，固定元数据 stage 区分；没有独立原文文本副本，正文依实际 source Ref 精确读取，核验原文位置/hash/角色、直接父边、固定身份和方法。仅 proposal 不是已获准记忆；grant 直接依赖原始分量及提议。撤回 proposal、grant 或真实原始分量会传播到后续真正依赖它的派生答复；被撤原 ID 不会回填或重新授权。否定/事实冲突需机主显式撤旧，修正不自动成为正向声明；同步后共存冲突双方拒出。同义等价候选不重复增加强度；独立节点并发重复经 canonical 选择仅一个，原文仍各自保留。
- inspect_proposal 仅机主查阅；review、revoke_grant、apply_correction 是可信机主审核操作，不暴露成模型工具。宿主必须在外层保持授权锁、普通模式、真实来源、证据复查；#217 的单权威写者与独立 floor 见证假设继续适用。
- approved_refs 返回无冲突且去重的有效 grant；project_approved(grant,allowed=...,private=False) 返回原话/来源角色、类别、渠道、source/grant Ref 与 expression。仅这类 grant 可作为批准认知输入，非 pending/receipt。输入原话时把 dependencies=(source,grant) 真正加入 #217 冻结票及实际生成依赖，而非仅拼字符串。已向 #218 发送实际接线接口。
- 真实生成角色承诺默认为 assistant_generated，既非已传输，也不等于履约。record_delivery 只能由可信通道的发送/播放器回执调用；delivered 与 playback_completed 不代表人确实听见。confirm_completed 需要机主审核及另一真实用户来源中逐字确认该承诺，显示 owner_confirmed_completed，而非工具执行成功。如未来把这些状态加入模型输入，必须另外合并 status_dependencies 中所指回执分量；#218 本轮默认只引原话，未注入状态。撤回确认来源后退回 unproven。

## 验证与限制

- Windows 与 WSL Ubuntu-26.04 各 **35/35**（#219 8 项、#214 15 项、#217 本轮 12 项）：
  `python -B -X utf8 -m unittest -q tests.test_web_cognition_projection219 tests.test_web_lifetime_cognition214 tests.test_web_memory_component217`。
- 合成真实双节点 SQLite：严格候选提议（无模型、无付费调用），未审 grant 拒绝、原文指针无副本、角色来源严格、长期偏好不受临时要求影响、重复无额外授权、冲突/否定需人工操作、跨节点冲突同时禁用、等价 grant 选一、普通/私密门禁、同一旧轮不能伪造渠道、已生成/真实回执/机主完成证明不同；撤回原始来源/审批许可/完成确认分别影响对应输出；远端已派生回复失效而独立用户原话保留，旧包回放、重建及重启仍不可恢复撤回 grant。
- 仅合成数据，无真实账号、密钥、听音、实际发送、真实 API、部署、迁移或性能声称。认知目录最多 2,048 个可见 claim，超过容量保守拒绝，未实现增量全文语义查询/海量长期审核目录；窄规则主动减少误记而非覆盖所有自然语言形态。已撤回源不能复活；另一个新真实用户断言可以产生新提议，新断言不等同旧被删记忆，不能用新断言重建已撤权历史答复。
- 当前候选分量的 strength/复核与动态遗忘仍沿 #214 设计，#217 新认知层暂未把完整强度持久化为跨端分量；approved_refs 是有效性且冲突/重复门禁，并非召回排序器。可信 transport 或工具执行回执来自更外层宿主，不能仅据模型返回字段声称已实际执行。

## 断点与下一步

- #219 已完成隔离候选；主控和 #218 负责使用已批准 grant + 原话在同一真实本机上下文冻结后提交，和普通角色/记忆后台的后续接入。先重跑本交接命令，再验证全路径：原始来源撤回/审核撤权传播、当前快照更换、同类冲突与低风险规则，无历史摘要重复。角色承诺审批/发送状态不能以字符串自行认证。
- 用户使用的正式 AMF1 与现网仍保持原状。生产分量协议迁移、管理后台真实权限接入、人工验收、安全与性能仍需独立准备。
