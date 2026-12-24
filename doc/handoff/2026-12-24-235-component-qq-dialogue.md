# 2026-12-24 · s5 QQ 普通会话与统一记忆候选 #235

状态：已完成

## 任务与基线

- Dot 子代理，feat/plan-history，HEAD cb2dc4a。承接 [#230](2026-12-24-230-component-qq-proactive.md)、#218/#232 与原 QQInbox、QQConversation 配对/回执。保留其他未提交及 #231 待冻结输入。
- 新增 amadeus/web_component_qq_dialogue.py、tests/test_web_component_qq_dialogue235.py、本交接。不打开真实 QQ、不发送真实消息、不接付费 API、不重新初始化任何真实绑定或日限额。

## 改动与决定

- ComponentQQDialogue(owner_id,inbox,receipt_db,runtime,transport,guard,permission_stamp,enabled=False,sources=None,proactive=None,resume_pending=None)：使用 Web 同一 ComponentEvidenceReply 实例与 ComponentStore，不另建第二份普通记忆、不复制真实正文、不从 QQ 自建独立对话人设。初始化只验证**已有**原 QQInbox/owner 配对与 QQConversation receipt schema，后者为 server=None、停止、cloud_enabled=False，只调用其既有事务 reserve/mark 和原 _event_op(sender,message_id) 身份算法，不能访问旧 AMF1 或服务。旧已处理/保留/不明 ID 不以新协议重新生成；原生已存在/已撤回 op 即使 receipt 缺失也拒复发。
- on_message 只接受旧 QQTransport 验证后的 QQInbound，原 QQInbox 检查来源、时效、附件、长度和重复。保留旧 inbox 的有界 pending、领取永久消费、文本及时清除及 hashed receipt；选用已绑定原 Outbox 时记录真实入站活动，活动写失败时 activity_ok=False，宿主主动授权门禁须同时检查此位。没有主动发送和定时任务。
- process_once 只在受信普通宿主 guard + owner permission_stamp 一致、非私密和启用条件下工作。逐条领取、原 receipt 先保留；可信 LocalAccess('qq') 进入 shared runtime，复核实际本机模型、当前权限和来源；成功原子 s5 提交后先将旧 receipt 标 done，再按宿主 gate 与 s5 来源锁核对**仍可见的实际提交回复**，以原消息 ID 固定 msg_seq=1 回复绑定 owner。来源/设置/时效改变时拒送。调用者应在授权/配对/路由/私密变更时调用 invalidate，取消旧 pending 和该 QQ 在途工作；共用宿主还负责正确的 Web/routing epoch，无跨模型调用锁。单一现有 QQ worker 权威写入是前置条件。
- 旧 inbox 未领取队列仍然持久。进程重启后，宿主通过 resume_pending(owner,stamp) 明确核验**同一绑定与授权**可恢复未领取的普通请求；未知切换/旧会话一律 hold；已领取、reserved、已完成以及未知送出的消息仍绝不重放。这不是自动迁移或默认恢复历史队列。
- 发送只认可真实 QQReceipt(ok=true,status=sent,非空可验证 message_id)。平台接受以后 #230 record_accepted_reply 绑定实际 assistant Ref，状态仅 platform_accepted，听见/执行仍未证。若已发送但附属回执索引写失败，保留原 inbox 确认收据、不再发；失败/不明或进程中断不重新生成/发送。旧绑定与去重状态不重建、不退款、不释放不明旧 reservation。若普通用户输入明确满足 #230 QQ跟进格式，则可在本次普通原生提交后由可信 sources 登记；不做实际送出，普通取消也走真实来源。
- 当前仅普通文字。电脑本机未就绪时明确通知未使用云模型；显式 /cloud 命令也不会调用云、不会耗减已有16次日额度、更不会偷偷 fallback。旧本机/云真实额度台账原样保留，旧生产语音/表情包不改，本隔离候选 /voice 会明确回复暂不支持而非暗中合成；媒体授权、真实语音回执接入及授权迁移属于后续。

## 验证与限制

- Windows **66通过、1旧用例平台跳过**；WSL **67/67**。专属 #235 **9/9** 两平台均通过：
  `python -B -X utf8 -m unittest -q tests.test_web_component_qq_dialogue235 tests.test_web_component_qq_proactive230 tests.test_qq_channel165 tests.test_qq_core167 tests.test_qq_transport166 tests.test_qq_cloud_budget186`。
- 实际旧 QQTransport parser/QQInbound（重连时真实 parser 重新接收相同 ID）、旧 QQInbox 与 receipt SQLite、原 QQTransport HTTP request 协议的合成 Wire 返回 QQReceipt；全程禁真实 HTTPS。共享本机模型替身前置 Web 写入可见，QQ 普通输入/真实提交回复可由 LocalAccess(web) 读回；双端 s5 同步后撤回清除派生引用，已撤回 ID 不复活/不重试。旧 AMF1 receipt 无新库条目仍拒重，成功回执、未知超时、重复、领取时崩溃、同授权未领取队列恢复、私密/改权/实际提交后撤回、机主明确跟进取消均通过。旧独立16次云台账预先用1次后保持逐项状态不变，PC离线、显式云及媒体 notice 无真实模型调用，验证发送成功后辅助回执标注失败也不会重发。
- 这是实际协议形状+真实合成 SQLite+Web 本机访问方法的定向联测，不是实际 Web 浏览器/手机 QQ 回复验收，未接真实 PC Bridge、真实发送、真实语音/表情包或付费，未迁移应用启动入口与服务。旧存量队列、账号、设备、去重、额度和独立见证正式迁移必须另获授权并核对。

## 断点与下一步

- #235 隔离 QQ 普通会话候选已完成。主控和 #232 后续采用同一真正授权的本机 runtime/普通 Web store，并接现有宿主 gate、现行单一 QQ worker、已有 owner/receipt/outbox 权威库。正式升级前核对旧 receipt / reserved / uncertain 和日额度并明确恢复范围；禁止用空库避开限额或重复送达。
- 当前不启动任何 QQ 会话、真实云 API 或媒体；正式真实语音/表情授权和 PC Bridge 端到端需后续验收。
