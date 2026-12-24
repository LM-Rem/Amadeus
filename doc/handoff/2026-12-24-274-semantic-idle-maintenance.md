# 2026-12-24 · 本机语义投影空闲可抢占增量维护 #274

状态：已完成

## 任务与基线

- Dot 子代理，feat/plan-history，HEAD cb2dc4a。承接 #265 持久语义投影、#261 同宿主前台优先空闲槽与 #271 冻结候选。#269真实五问授权已耗尽；真实历史向量化、真实 embedding/LLM、付费和部署均未再授权，本轮只合成普通库和本地假协议。
- 默认关闭。额外逐模型明确维护许可；每次最多8条、真实有效普通来源，前台新输入/私密/撤回/退出/权重变更及时取消，正常停机join；跨次续水位，绝不拉权重、启模型或持锁做全库语义推理。

## 改动与决定

- 新增 amadeus/web_component_semantic_idle.py：SemanticMaintenanceConfig(models=明确已配置模型tuple, batch=1..8, batches_per_idle=1..32，默认16)。独立授权开关，既有语义检索 enabled、已安装 embedding、普通当前请求/QQ许可和模型授权并不自动获得真实历史补建权限。仅可信宿主启动之前配置；CPU-only 现有固定 digest/dim/recipe/IPv4 loopback，已驻留元数据，显式 num_gpu=0、截断关闭。不存在任意URL、远端、API、付费、新模型下载、HTTP模型工具。无授权时现有本机词法/语义检索完全照旧，普通对话不触发自动 embedding。
- 每次已成功提交普通新答复后，按所选明确许可模型给 #261 同一 IdleSummaryHost offer 一项低优先级任务；若已有摘要，先摘要，后语义共享同一实际 worker/cancel token；不重复同答复、不另开后台线程、无持久任务队列或无界重试。空闲批处理最多16×8=128新项（可配置上限32批），批扫描≤128原生事件；达到库末尾/容量/授权失效/权重变化/来源变化/模型不可用/前台取消/此轮批处理帽即暂停或完成。未来普通答复及正常重启后的普通会话接续水位。没有在无认证会话的服务启动时主动索引旧历史。
- 将 #265 原显式维护的锁内推理与新自动空闲维护分离。空闲线程 under 同一普通 LocalAccess、host/runtime context 和 native store/投影锁，取当前合法完整 Ref、正文及 cursor/revision/stamp（仅这一小批临时内存）。然后释放全部 host/native/sidecar 锁，通过现有 _CancellableBody 对真正本机 HTTP status/body 读取轮询取消；document POST 之前再次验证 owner/epoch、所选前台模型仍已驻留原权重、embedding 仍同模型权重、native 修订/Ref 原文/旧游标完全一致。收到后同源和授权再测，原子写入量化封套及新游标。新用户输入抢占时只丢待处理临时批、保留旧合法投影/水位；禁止迟到响应恢复已撤回来源。真实 private/logout/权限失效清派生投影和临时证据；权重变化清相关投影并暂停。模型调用或网络错误不重试。客户端取消可关闭本机请求，不能假设 Ollama 内部运算会瞬时停止；尚未真人测CPU释放及端到端延时。
- #218 只在真正 native reply 提交后追加 idle offer。#261 追加同答复维护合并接口；额外精确 anchor cancel_answer 与维护渠道记号，使独立 QQ 撤权/关闭仅取消该 QQ anchor 原任务而不取消其他 Web 前台/新任务。普通 Daily 新输入仍原同槽取消，私密/注销/切换及停机先信号取消后清理；停机外层 join 实际共享拥有的worker，然后关闭派生库/主库。未改 #275 候选预算构造。
- Daily.bind_semantic_config(config,maintenance=...)、persistent_host(...,semantic_config=...,semantic_maintenance=None) 明确双重授权，禁止维护配置缺失语义投影或指定未配置模型；实际绑定原共享 IdleSummaryHost。正常 owner-only /api/live/status semantic_coverage 内添加 maintenance enabled/state/models/单批帽/每次空闲批帽/成功批数/新增和末批量，正常界面 meta-context 状态显示空闲补建中、等待空闲补建或暂停；保留 #265 已建N条/未命中≠不存在，私密不输出。不会将现有条数等同终身全部历史已语义化。
- WitnessBoundStore 单独挂载本机投影（即使维护关闭也应保护已有语义副本）。本地 withdraw、agenda 修订、remote ingest 及 rebuild 原生提交后立即在内部清理已无效/退休的精确向量并更新水位，不调用模型，失败仅关闭/清理派生投影而不得把已提交 native 变更当作可重试失败；先信号取消受影响维护，后续源重读而非重放旧副本。该功能不把向量同步进其他节点或真实主库，保持独立见证约束。

## 验证与限制

- 新增 tests/test_web_component_semantic_idle274.py。首8/8 Windows 36.872s、WSL 12.176s；新增第9项真实本机假HTTP在途撤回后 Windows 9/9（40.486s）。WSL扩展回归62/62（71.574s，连接恢复后取出结果）覆盖 #274/#261/#265/#245/#260/#249/#255/#218。Windows该扩展会话未获输出，PC连接重连超时，不当作通过。第10项独立QQ取消在途测试因连接断开CreateProcess未执行，确认文件未写后已恢复补写；最终新增10/10 Windows（38.427s）与 WSL（16.594s）全部通过。
- 实际合成HTTPS日用：默认语义检索设置启用但未给维护许可仍无HTTP；错配模型拒，19条旧普通加新问答，2×8批后16条暂停、重启零重嵌，下一轮累计21条完成；批量不超8、CPU既有模型固定options、原话不含未授权助手句。fake embed故意阻塞10s，新输入/私密/停机在<4s返回，确认worker结束、迟到响应不落投影/不推进cursor，后续普通会话续水位；本地撤回/远端撤回/日程版本修订立即从实际vec表清源，无附加embedding；权重变化无提交不再自发重试；同一IdleSummaryHost真实摘要回调先行/语义后行/前台抢占，旧答复拒重复。第9项在实际POST阻塞期间撤回亦<4s，旧回应不存、后续仅索引仍合法来源；第10项真实合成QQ gateway接收、假Tencent平台文字 ACK 后在实际fake CPU embed等待时单独关闭 QQ，<4s停止该idle anchor、未推进向量游标；同宿主随后普通Web新回复仍可完成有权空闲补建。
- 实验只验证小合成库与client任务/真实localhost假协议，没有真人/真实数据驻留、真实Ollama释放调度或TTS，未测32k派生条目大规模撤回 metadata/写盘延迟；本地安全清除仍依原生权限和独立见证，不能当作彻底擦除设备残留的证明。实际授权另外需要用户明确允许旧普通对话本机 embedding；默认关闭、未设置真实服务、未调任何真实模型/付费/API。

## 断点与下一步

- 共享源码已交 #275，功能代码稳定，新QQ精确anchor取消已落盘/import；最终双平台专项通过；主控已获另一次许可完成 #275 真模型预算复测（3/3、日语正确ZK-427与两负例弃答），本轮无额外真实模型调用。实际现网权限与数据不动；根主控另行处理真实模型召回五问后续候选预算优化/正式切换。
