# 2026-12-24 · 双端组件迁移切换栅栏与抗崩溃协调 #247

状态：已完成

## 任务与基线

- Dot 子代理，feat/plan-history，HEAD cb2dc4a。承接 [#203](2026-12-23-203-amf2-cutover-plan.md)、#210 只读预检、[#221](2026-12-24-221-component-migration-prepare.md)、#237/#245。新增 amadeus/web_component_cutover.py、research/clients/web_component_cutover247.py、tests/test_web_component_cutover247.py、本交接。保留冻结与既有未提交工作。
- 未进行生产迁移，不读真实数据，不 SSH、不付费、不连接 QQ。不启动实际服务，不移除 #221 INSPECTION_ONLY。后续 #245/#249 已告知这一准入候选的接口及禁止推定正式许可。

## 改动与决定

- CutoverSpec 只允许 synthetic-only，绑定新 pair、epoch、独立 approval 标识、已经由可信 #221 停止双源完整核验的 lineage 摘要和明确所选旧用户 op 集合摘要/数量，三种身份须不同。#221 原有 conversion 保留原日程版本和撤回，仅明确选举的独立旧用户原话迁入，**零旧助手**。使用原有 #145 进程拥有的实际停止合成两端、#210 各节点 metadata-only、#221 真 SQLite 合成迁移。迁移目标副本先放进独立临时 cloud/pc 目录及分开的本地 floor，仍保留 INSPECTION_ONLY；本轮不改变生产宿主 readiness marker 或创建可真实服务的旧路径。
- 每个真实独立子进程只检查自己停止合成旧文件和自己新组件副本，验证 #210 本地绑定/完整水位、精确旧库文件指纹和 QQ meta；新目标依据实际原生事件 wire/content digest/连续序列、头水位/收到/修订/精确 metadata manifest 及确实选择的独立用户 Ref。两端各持不同合成 HMAC key。HMAC 签名绑定角色、阶段、完整 spec、旧冻结摘要、新 exact target 和共同挑战。只把内部证明交协调器；外部 public status 是阶段、布尔和角色列表，不显示密钥、业务正文、旧身份、路径。实际停写和旧完整 lineage 由本进程持有 #145 fixture 与 #221 assert_current 证明，HMAC 不是生产远端主机认证。
- CutoverCoordinator 真实持久 SQLite，主控制账本与另目录独立 floor 用 ATTACH rollback-journal 事务共同保存，每次打开复验两份一致、密钥指纹和绑定，不自动重建。F0 两个独立停写节点本地报告均合规、完全同步数值交叉匹配才进入 F1；F1 两端新精确 manifest、角色/序列、新 pair/旧明确 user 清单一致且无未知助手；F2 双端独立重开再比同一目标和旧冻结状态。prepare_commit 发持久随机共同90秒挑战；F3_CHECK 必须两节点用相同挑战再核验当前精确 F0/F2 并各签一次，过期需重新双端确认。任何被可信探针发现的变更/冲突都持久 ABORT，不因先成功一端而激活。
- F3 commit(approval=...) 仅在两端新鲜 F3_CHECK 后在独立 floor 一起持久提交共同 epoch，再发给各节点已认证 token。提交响应丢失或协调器重启后同一 epoch/token 幂等返回；缺任一节点、错误/过期挑战、未明确 approval 或已闩闭拒绝。admit_new(store,witness,role,token) 每次读真实 coordinator/F3、角色、pair 和 token；首次目标必须仍与准备时完全相等，后来目标水位单调且独立 #237 witness 还需核验；失败持久阻断，走前向修复，不把 F0 恢复为日用。ABORT 在本候选也不自动恢复旧端；status 始终 production_cutover_allowed=False、old_start_allowed=False、qq_resume_allowed=False。即使新端都已启动，正式 QQ/云及旧端恢复都须另做操作员授权、证据验收。
- QQ 既有 owner 合成绑定、原 QQInbox pending/claimed、QQConversation reserved、原 Outbox uncertain/尝试、原 DailyQQCloudBudget 15/16 已使用计数一起放回同一旧四文件。#210 摘要及四文件全字节合成指纹贯穿每阶段，任何意外新动作/状态变化拒绝；没有调用实际 QQ/下载、没有创建替代旧队列/回执/额度、没有把旧主动意图按新身份重算。F3 后旧四文件仍字节一致。真实迁移中的旧队列继续隔离，已领取/已发送/结果不明/已占额度永不重发退款；仅在真实同一绑定和单独授权、队列匹配明确后恢复新的普通候选。未验证真实旧主机配置和实际 owner。
- 子进程 harness 仅接受本机临时 #145/#247 合成标识及固定路径；新候选写入也是明确合成内容，需 token 和独立组件 witness。真实 os._exit(77) 注入在新事件与独立组件 witness 已推进、但协调器还没登记进度处，实际还原新主库及本地 floor 为旧副本后，admit 依独立见证拒绝并闩 forward_repair_required，绝不返回旧写入服务。#245 后续可在 validate_existing、原生/witness 审查完成后且监听之前挂 admit_new 的生产审阅版本；当前只合成接口。

## 验证与限制

- Windows、WSL 各 **19/19**（#247 7 项、#221 6、#210 6）：
  `python -B -X utf8 -m unittest -q tests.test_web_component_cutover247 tests.test_web_memory_component_migration221 tests.test_web_memory_preflight210`。
- 专属7项包括：真实双端停止与 #221 只选 user、不选旧助手；两独立进程阶段认证与新槽写入/重启；F2 缺端、ABORT、伪造探针；F3 最终挑战必须双端、过期重新确认、协调器提交结果丢失后同 epoch/token；旧 QQ 最后核验时意外占用第16槽拒绝；F3 后未获批准目标写入闩停；新子进程 crash 后两文件恢复拒绝；单独还原协调器主库而未还原独立 floor 拒绝。未创建真实业务/账号、未付费、未发送外部消息。
- 未实现真正生产两主机停写和双端身份认证/HMAC密钥生命周期/确实独立的外部存储故障域；元数据数字本身不证明旧双端正文一致。本测试在同一机器多个真实进程和独立临时目录，不能冒称真实跨机容灾或原子目录改名。控制主与独立 floor 全一起回滚超出本地见证能力；真实使用必须放到独立故障域且不同时恢复。挑战后的主机状态靠真实停写 gate 和入场二次精确校验，不能依赖签名代替实际停写。真实暂停期间若出现非预期 QQ 活动/跨日无法核验摘要，保守封闭并重新显式审核，不调整额度使其强行相合。

## 断点与下一步

- #247 隔离协调器完成；生产真正迁移、实际主机/证书/文件封存、F0 双端控制和真实 F3 用户许可尚未具备，本轮绝不碰生产。正式运行时配合 #245 持久宿主在监听前验真实激活令牌与独立见证；#249 QQ 再启用需重新核对同一原绑定、未清空队列/去重/每日额度和另行批准，F3 本身只使经过验证的合成新槽可前向活动。
- 如果回退或见证不一致，默认维修新槽而不打开旧权威。旧服务恢复条件和外部备份仍由 #203 所述正式受控流程及机主单独许可负责。
