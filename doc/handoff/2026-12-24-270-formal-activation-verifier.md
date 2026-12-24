# 2026-12-24 · 正式切换签名责任链与激活记录校验候选 #270

状态：已完成

## 任务与基线

- Dot 子代理，feat/plan-history cb2dc4a；承接 [#258](2026-12-24-258-amf1-cutover-runbook.md) 正式运行清单、[#247](2026-12-24-247-component-cutover.md) / #260 仅合成协调与持久同步、[#252](2026-12-24-252-amf1-offline-conversion.md) 已批准双冷备转换、#267 现云模型外发边界。仅新增 amadeus/web_component_formal_activation.py、tests/test_web_component_formal_activation270.py、本交接；不改共享日用/同步/正式启动器及冻结候选，不触生产或读取真实状态，不SSH/实际启动/付费/部署。

## 改动与决定

- 新增正式切换**独立签名责任链验证器**（无 CLI 执行器、无签名私钥、无启动/部署 token）。使用现有明确固定绝对路径及可验证文件 SHA 的 OpenSSL Ed25519 公钥验签，临时文件只存公钥、规范化签名消息与签名，无网络、无 shell、无安装/付费依赖。Ed25519 SPKI 固定DER、唯一公钥身份，签名格式、域分隔、规范 JSON 及逐阶段前一签名摘要；合成与 formal-production 域不同，原 #247 HMAC/合成令牌不可接收。预先受信的 owner-control root 必须由真实宿主独立配置，不能从切换文件、普通网页、模型输出或测试密钥生成、信任或选择。根签署 enrollment 约束 owner、cloud、pc、witness 四个互不相同的签名公钥/权威身份，新节点叶证书 pin，cloud/pc/witness 三个不同故障域及见证可持久、防同备份回退的**签名声明**。密码学能校验声明来源和内容，不能自己证明现实里的物理第三域或真实用户批准；本模块明确 actual_independent_physical_domain_verified=false，不自动购买/设置外部见证。
- 八个不同的人类批准记录固定顺序，带单次 decision ID、明确 scope/detail 摘要与截止时间：align、freeze、cold_backup、inspect_shadow、select、convert、prepare、activate。前一阶段签名证明决定下一次需批对象。align 单独允许现有配对同步，并绑定先前批准的QQ日额度底线；freeze 只在两端真实身份/序号/head/received/confirmed/完整事件数相同、无held/unstable 后，双方各自签实际全部旧 writer 与未决动作处理的完整状态，任何变动不能用旧对齐重放；冷备与选举的签名决定 ID 必须精确匹配 #252 冷备批准及独立选择策略，不能另外拿一个授权或合成记录。
- 冷备节点签旧业务和同步文件的原件/独立副本两SHA、批准清单、严格原身份、同确认水位、私有权限和附属保留。云签QQ四个账本(inbox、dialogue、proactive、daily_cloud)原件/副本逐SHA、原 owner/实际授权策略摘要、同一 UTC+8 日期两个每日16额度及已用/尝试底线、各状态聚合，拒未决 pending/claimed/uncertain、未知、旧额度减少及跨日无法证明；不得因换 pair 清零、猜队列或重发。同日只容许真实已占用增加。日期变化须另行重新核验和审批；不自动更新预算。隔离核验签同一次冷备证据、双方全量 lineage 和合格独立原话计数/摘要、旧助手不可入模；选择签策略/精确选举文件/选择摘要/计数。
- 转换与激活分离：真实 #252 新 pair、全新 epoch（不同旧双身份和批准ID）、同一 #252 inspection-manifest/selection 内容摘要、原文选择和目标完整事件摘要；双方新 s5 原生确认水位、当前修订与 stamp、零旧助手/其他未知分量。准备阶段进一步签同一审核发布包 SHA、同一逐文件允许清单及摘要、每端实际 launch 配置摘要、新ca/互信节点证书 pin、完成双向确认 mTLS receipt 水位、原QQ四账本及原授权/额度精准复用，并明示旧栅栏持有、新写者/公网/QQ/付费/模型均关闭、无新外部副作用、INSPECTION_ONLY 仍保留。正式 activate 签只允许内部准备、外部通道空、无新增消费；真实恢复各渠道仍另独立批准。没有签名实际收集器可从真实主机自动产生这些证据，不能把字符串真值/自签声称当实际证明。
- 独立见证必须在 owner 签 F3 后发给双方极短90s新挑战及独立单调 sequence（大于可信外部已有底线），绑定 exact 已确认目标水位/stamp、第三域及旧栅栏、无pending；两端分别重新实际测同一 challenge 与 READY/冷备/停写签名摘要及无副作用，然后见证签最终 COMMIT，序号恰增1。验证者另生成新随机 nonce、接见证对此记录 SHA 的新 live/latest 签名（15s窗口、非原F3 nonce、同一最高序号/epoch/pair、无阻断/未决），旧COMMIT文档自身不构成当前许可。前一单调序号必须来自独立持久可信位置而非签名文档自身。
- API：可信宿主构造 TrustAnchor(purpose, authority, public_key, pinned_sha256)（根域外预置、不是文件可自行选的根）、OpenSSLVerifier(executable, expected_sha)，调用 verify_record(anchor,enrollment,record,crypto,latest_proof=...,verifier_nonce=...,prior_witness_sequence=...,now_ms=...)。返回 cryptographic_chain_verified=true 仅说明提供责任链的密码学/结构/时序/一致性成立，仍**永远** production_activation_allowed=false、startup_token=None；require_live_production 在读任何真实文件或启动前硬拒。实际独立见证远端原子消费最高 fence 的活协议、真正受信 enrollment/owner 审批获取和真实旧写者持久栅栏均未实现/未获许可。此版本不从任何签名/JSON/合成验收直接发真实上线许可。
- 只有当前PC+单台ECS时，两端业务备份之外互证可作较低成本保护单端回退；同时回退不能保证，不能冒充第三域。没有可信独立第三域或实际双端停写无法确认，保持真实 activation 拒绝。是否增设只持最少身份/水位/撤回证据的真正外部故障域与费用须本人另批，不上传对话/凭据，不自动购买。现有只准真实#256元数据预检的许可及旧QQ每日16配额不变。

## 验证与限制

- 首轮 Windows/WSL 专属7/7；加强 #252 真冷备批准/精确选择文件与转换清单签名绑定后，Windows、WSL 最终各27/27（#270专属8、#258 7、#252 8、#224 4）通过。Windows 84.996s，WSL 3.921s。命令：python -B -X utf8 -m unittest -q tests.test_web_component_formal_activation270 tests.test_web_component_migration_runbook258 tests.test_web_component_offline_migration252 tests.test_web_component_transport224。
- 完整合成双AMF1旧源停写复制/原件SHA、精确普通用户选举、真实 #252 新 s5 两 SQLite、实际新双叶 mTLS 回环重复确认、独立合成见证、原QQ四账本1/16及主动0/16、实际临时Ed25519根与四私钥签名；逐文件真实合成发布ZIP与两个新配置SHA、完整 owner 审批链和第三域挑战/最后双边/新nonce最高见证；验证前后源/旧QQ/新目标文件摘要不变且 INSPECTION_ONLY 保留。拒改域/旧HMAC、根签同第三域/非耐久见证、非owner签、旧水位或writer不明、冷备SHA/明确批准ID/选择清单错证据、旧额度倒退/跨日/不明队列、换新代码或mTLS、旧助手入模、最终新数据/外发、旧见证重放/伪新nonce/未决；不构造任何真实启动 token。
- 只验证合成可信声明和实际本机密码学/回环交换，未核证现实中的物理独立故障域、真实 owner 签密钥、真实部署配置/服务/数据、正式签名生产收集器或外部见证持久原子F3消费；因此不可据此启动真实服务。

## 断点与下一步

- 本轮验证与交接完成，主控登记并冻结。按主控最新指令暂停共享开发，等待真实下一步另行评估与许可。当前真实迁移仍必须另行取得实际同步、停写/冷备/选择/正式切换等许可及实际双端可核实责任链。
- 真正候选启动控制面不得接收该文档验证结果、#247/#260 synthetic token 或任意标记作为激活。下一工程缺口为受保护的实际 owner root enrollment/各端受信收集器、跨物理独立见证活挑战与原子单调消费协议、正式Win/ECS入口/watchdog拒旧、真实新mTLS+边缘接线以及原QQ授权/去重账本安全接入。不可确认时保留维护/不启动，不能靠旧整机快照覆盖恢复。
