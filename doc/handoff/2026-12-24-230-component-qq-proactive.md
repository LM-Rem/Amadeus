# 2026-12-24 · s5 主动回忆与 QQ 跟进安全适配 #230

状态：已完成

## 任务与基线

- Dot 子代理，feat/plan-history，HEAD cb2dc4a。承接 [#217](2026-12-24-217-component-store.md)、[#219](2026-12-24-219-cognition-projection.md)、[#222](2026-12-24-222-component-lifetime.md)，和 #218/#225 协调。
- 保留已有未提交、冻结候选、真实数据。新增 amadeus/web_component_qq_proactive.py 和 tests/test_web_component_qq_proactive230.py；复用 QQProactiveOutbox、既有 Policy、额度、去重；不连接 QQ、不发送真实消息、不部署、不调用付费，不另建配额系统。

## 改动与决定

- ComponentQQSources(store,clock=...,policy=...,enabled=False,memory_enabled=False,allowed=...,private=...,authority_node=...,agenda_allowed=...)。默认关闭。每次预览和独立 resolve 都以本轮 s5 完整有效来源、真实版本、当前授权及 UTC+8 日历重新核对；已撤回/改期/闭合、冲突、过期、许可失效一律拒许。preview(query) 只给有证候选、不碰 Outbox，普通问候查询不翻旧账；已向 #225 发送接口。独立的显式回忆不是主动资格。
- 日程采用明确的候选结构 agenda_body(title,YYYY-MM-DD,followup=active|paused|closed)。只读当天当前赢家，暂停/关闭/已删除/改期停止；两个节点同 epoch 竞争即便原生已有确定赢家，也不用于主动提醒，直到机主新版本解决。#225 展示用自由文本和旧记录不猜测、不自动获得权限。可附加既有宿主的暂停/忽略门禁。
- 个人长期跟进沿旧 QQDailySources 精确本人语法：QQ跟进｜兴趣/经历/约定｜标签｜日期｜内容；QQ取消跟进｜标签。仅同一已明确绑定 QQ 权威写者节点的刚提交真实 user/assistant 分量，不能从模型回答或历史迟到回放补录。日期在原声明之后0–7天，候选仅在当天，旧明确标签替换/无效更正/取消先撤原 grant，回复或旧包不会复活。claim 只存 label/hash/真实来源 Ref，现场还原逐字跟进内容。
- 角色承诺候选必须有 #219 真实批准 grant、#222 明确重要且允许主动的独立策略、有据且未确认完成、仍符合强度与主题资格。策略签发起最多7天不自动延长；用户反复复述/确认不会自动制造第二次发送版本。旧角色输出不是履约；已确认完成、审核撤销、策略撤权、冲突立即停止候选。默认不额外调用模型，可信宿主可沿旧 Outbox 的 decide 严格布尔选择，不能创作新待发送内容/收件人；实际模型连接和预算仍由原宿主门禁处理。
- ComponentQQDispatch(sources,already_bound_outbox) 必须复用同一 owner、Policy、clock 和已有数据库，不会自行初始化、更改启用开关或设第二份额度。offer_current/dispatch 复用原队列、每日上限、静默窗口、防重复和未知发送状态。原 Outbox 在真正发出之前已提交 reservation；新增最后一步宿主稳定授权锁和原生来源锁内独立 resolve，比较全候选及实际 Ref、现授权与启用状态；任一改变拒调用 transport。调用必须返回实际 QQReceipt(ok=true,status=sent,非空 message_id) 才算平台接受。未知/异常保守占用一次尝试且不重复。已成功传输后的旁库回执写失败不把已成功发送变成重试；body-free attempt_status 反映旧 Outbox 实际尝试状态。宿主应串行处理权限变化/状态与外部送出，不能从模型工具暴露 transport/审核。
- 真实普通回复 record_accepted_reply(assistant_ref,actual_QQReceipt,media=text|voice|image) 只接受权威宿主实际平台接受回执，持久保存 source Ref、媒体类型和回执指纹，无消息 ID/正文副本；reply_status 区分 platform_accepted、听见未证与执行未证。真实听见只有 voice 平台接受之后的另一真实用户逐字确认 + 机主可信审核，才可记录 owner_reported_heard（用户报告，不是设备监听）；撤回此源后恢复未证，送出事实仍是平台接受。实际工具履行绝不能由模型宣称，commitment_status(grant) 只显示 #219 真实独立用户来源的 owner_confirmed_completed 等状态及其实际 refs。QQ 平台回执不是对方看见、听见或实际履约的证明。已向 #218 发送接口；没有改其正常提交逻辑。

## 验证与限制

- Windows **67通过/1平台跳过**；WSL **68/68**，合成 SQLite、模拟传输：
  `python -B -X utf8 -m unittest -q tests.test_web_component_qq_proactive230 tests.test_qq_proactive169 tests.test_qq_proactive180 tests.test_qq_proactive185 tests.test_qq_cloud_budget186 tests.test_qq_cloud_route187`。
- 专属 #230 10项，双平台均完整通过：旧自由文本不猜日期、日程改期/暂停/冲突/撤回、跟进替换/取消/旧源重放、明确角色承诺策略及完成撤回、普通问候、权限/私密失败、reservation 之后最终源撤回完全不调用模拟传输、unknown 不重发、旧 Outbox 原16次日上限真实本地演练、平台接受/真实语音接受后机主听到/独立履约确认及撤回。旧主动和日额度/云路由定向回归通过；没有开启真实云/QQ 模型或真实支付。
- 本轮是 s5 隔离适配和合成 outbox 体验，待旧 AMF1/AMF2 状态与真正 QQ 单一绑定迁移明确授权后才能正式使用。不得以新 outbox 空库绕开旧日额度/去重/保留的 uncertain 或 owner 启用状态；#230 本身不迁移。实际角色承诺类别、个人跟进与日程均需可信真实来源，单一授权写者是明确前置条件。已有自由文本日程不自动转换。源目录安全容量2048、候选每批最多24，超过容量拒绝而非推测；没有验证真机通知或真实调用延迟。

## 断点与下一步

- #230 候选已完成。后续主控可将 preview 用在独立 #225 页面，普通回应可信 transport ACK 可接 record_accepted_reply；正式升级前先核对旧绑定/启用状态、未发/保留/未知发送的持久证据、日计数与独立写者，完成单独迁移验收。
- 正常产品的真实自动通知、手机收听、正式服务部署和跨端来源迁移依然待授权和人工验收；不能把合成平台 ack 作为实际用户收到了提醒。
