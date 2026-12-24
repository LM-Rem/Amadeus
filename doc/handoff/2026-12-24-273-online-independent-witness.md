# 2026-12-24 · 双域互证与保留的独立第三域在线见证候选 #273

状态：已完成

## 任务与基线

- Dot 子代理，feat/plan-history cb2dc4a；承接 [#270](2026-12-24-270-formal-activation-verifier.md) 正式责任链及 [#258](2026-12-24-258-amf1-cutover-runbook.md) 运行清单。起初补第三域在线见证，14:35 主控转达本人明确选择“双端互证，接受同时回退限制”，不新增独立设备/费用，故优先交付明确双域 profile，同时保留第三域模式。
- 新增 amadeus/web_component_dual_witness.py、amadeus/web_component_online_witness.py、research/clients/web_component_dual_witness273.py、tests/test_web_component_dual_witness273.py、tests/test_web_component_online_witness273.py、本交接。没有修改 #271 冻结、共享日用或真实启动器； no true profile activation，无真实数据、账号、SSH、实际部署、外部API/付费或购买。中途电脑断连，重连后已完成全部实际合成回归；不把断开前未运行的测试冒称完成。

## 改动与决定

### 用户选择的双域模式（实际优先）

- 分立 DualProfile：预先可信 role-root Ed25519 根签专用于 pair/epoch、owner/cloud/pc 独立公钥和双端不同故障域、两个方向专用 mTLS leaf/CA pin 及已对齐初始水位/撤回集合，另由可信本人角色签 exact RISK_STATEMENT 及仅选择双域风险 profile（不是正式启动、未新增支出）。用户选择原句并不等于真实密钥签署、实际证书配置或 F3 批准；合成域独立、无#270第三域令牌降级。同一台机器临时fixture不宣称真实物理独立。
- 完整风险文本：双端互证，接受同时回退限制。两端整体同时回退无法保证；单端整机回退且对端从未见证的离线新写也无法保证；冷启动或恢复无法复核对端时保持封闭；已运行的正常断网可在本机独立见证下继续普通写入。不新增第三设备或付费。生产签署与正式启用仍需真实、明确的本人独立许可。
- 每端本机业务、native floor、已有独立 ComponentExternalWitness、另建对端单调证据 main/floor 五处独立保护目录；入口必须检查本机原生 head/received/revision/stamp、墓碑和退役/失效集与独立本机见证最新记录精确一致，未决意图/ingress拒绝。另以 opaque 哈希存对端已见目标与失效证据、水位、epoch；双SQLite main/floor 事务核对，不存对话、凭据、角色素材。对端曾见更高水位/撤回证据的真实或恢复旧端，后续不能让留存底线倒退；本地独立见证留存时，恢复业务+native floor 即便离线也拒。整机恢复也丢本地见证时，只能在对端记得更高状态时拒；两端同时恢复全部独立证据、或对端从未见过的离线新写整体丢失均无法绝对防护。
- DualSession 初启/恢复始终不允许普通读源、普通写。通过两个固定pin、回环真实专用 mTLS 及 Ed25519 双向挑战 hello→hello-reply→confirm→confirmed，短时随机一次 nonce、请求/响应摘要、pair/epoch、风险档和实际当前双端水位/撤回证据重新确认；不接受旧确认重放、错证书/角色/档案、错绑定。冷启动即使对端在线认证，若双方未确认同一水位或撤回/退役证据不一致也保持封闭，先在维护态经过真实受信同步补齐才可再互证。恢复期对端不可达保持拒启；仅内存中的本进程已核实运行态，普通稳定断网不强制交互式启动确认，可继续本机独立 native 写，原独立见证 advance 后才响应。
- 一旦已运行时从对端实际收到更高撤回/退役证据而本地未同步，source_gate 及普通写拒绝；保护性本机撤回可以继续。本机未联网时无法假装知道远端刚做的删除，联网后新源确认须对齐，不能将离线视为全局一致。
- API: DualProfile.validate；DualLedger.initialize_fixture（外部已有私有fixture）；DualSession(store,witness,ledger,profile,signer,synthetic_root,clock) 的 listener/reconcile/status/source_gate/append_turn/append_agenda/withdraw。真实合成独立进程 worker 自己打开其 native 与本地独立见证，所有真实 witness 请求走回环固定 mTLS，测试的 native maintenance transfer 仅在自有fixture后台显式调用；正式跨机 native mTLS/冷启反向通道及服务持久 lease 由 #260/#277 真正部署接线计划后续完成。DualSession/reconcile只给 **运行态互证证明**，没有真实F3/新旧切换/外部服务启动授权；require_real_dual_startup 硬拒，结果 production_allowed=false/startup_token=None。

### 保留独立第三域模式（当前不购买、不启用）

- WitnessLedger 为独立第三域轻量在线候选：绑定#270预可信根、owner额外签专用见证bootstrap、pair/epoch与新mTLS两条独立专用lane（不同于既有同步证书），两节点以其不同 Ed25519 角色签请求；见证对每个精确请求签响应、序号及当前状态。第三域 SQLite主账本+独立floor在 rollback journal/ATTACH 同事务，持久保存单调水位、revocation 序列链和事件/目标摘要、未决意图、F3最少状态。仅保留哈希和最小元数据；无正文、私有签名密钥、用户口令或原始API key。TLS/签名私钥独立由受信fixture signer持有，不写账本。
- Online F3：见证先验owner正式链 activate 范围与双READY/实际水位，给新短时挑战；实际签两个final后在线生成COMMIT及另一个 verifier nonce 的最新签名，重用 #270 全部 Ed25519 责任链、owner八个审批/冷备/QQ/旧writer/新无副作用检查，才在SQLite原子登记合成F3。每个角色同一 record_sha、同一 commit_sequence 和初始水位的 claim 用真实事务一次性消费；同一角色两个并发请求只会一个成功，丢响应不给第二份准入。双方均消耗前处于已提交未全部消费的封闭状态；旧见证/旧端mark、过期/错nonce、回退/未知下拒绝。实际 live 第三域固定 transport、物理部署与授权不存在，任何合成状态生产_allowed=false/startup_token=None，require_real_third_domain 永拒。现行用户明确不增加第三域费用，故不自动部署此备用方案。
- 撤回先 reserve durable opaque event/target digest 意图，完成原生真实撤回后 witness 才追加不可回退目标摘要链并确认新的单调水位，没同步的一侧拒旧源，按已真实应用的累计撤回链确认后才恢复。记录目标有明确容量上限，不能静默截断。两端固定 mTLS lane 共用同一独立合成见证进程内的SQLite事务；该测试不是证明第三物理域已存在。

## 验证与限制

- Windows 和 WSL 均 **7/7**（双域专属5、保留第三域2）。双域 Windows70.442s、WSL47.183s；第三域 Windows18.413s、WSL1.446s。命令分别：python -B -X utf8 -m unittest -q tests.test_web_component_dual_witness273 与 python -B -X utf8 -m unittest -q tests.test_web_component_online_witness273。
- 双域真实两个独立进程、每端真实 SQLite 原生库与本机独立见证/对端floor、专用真实回环 mTLS；首次冷启动拒写、确认后双方运行态；confirm 重放拒、原进程断网写成功、重启+对端不可达拒、未同步冷恢复拒、实际维护态 native 同步后重新核实；PC恢复业务+native floor 的旧状态被独立本机见证拒，PC连全部本地见证恢复旧状态时被对端仍较新留存水位拒；新撤回对端已知立即阻断旧源/普通写直至 native 同步。错误风险文本及真实 startup 入口拒。
- 第三域复用实际 #270 合成 AMF1冷备/转s5+签名链，固定双lane实际回环mTLS、在线签挑战/COMMIT/latest；并发同角色消费恰1个成功、重复消费拒、两端消费后真实合成native撤回仅上传摘要并保守阻断旧源，未确认/老水位拒；独立见证主DB旧恢复而floor保留拒、服务不可达拒。无真实第三故障域或真实生产使用。
- 未实施/未验证：真实 owner/root/设备签名、用户实际选择profile后的正式F3真实授权、真实ECS/PC独立保护位置/跨物理 mTLS冷启通道、所有新正式入口的运行/恢复/撤回强制接线、双域高容量分段撤回证明（当前每类4096摘要上限，超限拒不截断）、两端整体同时回退及对端从未见证的整机离线写入不可证明。持续运行中物理断网与重启恢复不可混淆；两个本机进程不证明两物理故障域的现实保护策略。待实际另批，不模拟真已上线。

## 断点与下一步

- 主控登记、冻结合成候选。用户最新要求完成当前阶段后暂停，本轮结束，不开新任务/真实生产流程。不自动同步、停写、接触实际旧冷备或购买设备。
- 后续若本人决定继续，正式切换实际先独立批准双端变更同步/重新取水位、停写/冷备/旧史策略、完整真实 profile 风险签批和F3批准。#277/#278 实际入口候选应把 cold_boot_fresh_peer_required 和已运行 offline/local witness gate 接到实际 day-use/native、后台、QQ/外发；在无法联系真实 peer 或独立证据不明时冷启动封闭，只在实际真实 owner/profile/pair/epoch/旧栅栏批准可核时决定上线。双域互证不等于独立第三域，更不等于真实正式许可。
