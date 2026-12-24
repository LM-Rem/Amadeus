# 2026-12-24 · 分量日用持久宿主 QQ 合成协议接线 #249

状态：已完成

## 任务与基线

- Dot 子代理，feat/plan-history，HEAD cb2dc4a；承接 #235/#230/#239/#245，同一宿主/原生分量库与日用人格；保留已有工作树与冻结包。已与 #247 协调：F3 仅新普通隔离槽许可，不等同 QQ 恢复；旧 pending 不自动领取，旧 claimed/unknown/sent/spent 不重发、不退款。本次只新合成绑定和独立测试票据，不接真实QQ/旧业务。
- 新增 amadeus/web_component_persistent_qq.py、tests/test_web_component_persistent_qq249.py。不改旧QQ、#245/#241/#242、正式生产环境及冻结包。

## 改动与决定

- SyntheticPersistentQQ(server,explicit_fixture_root,owner,transport,connect,...) 严格限 #245 合成持久宿主、synthetic-owner/app ID、非 live QQTransport、固定同 pair/node/owner SYNTHETIC_QQ_ONLY.json、与 s5 ledger/floor/外见证非嵌套的专用已有 inbox/receipts/outbox/budget 文件及原绑定。已有16次 DailyQQCloudBudget 不自行建库、不清历史扣次，同进程引用 server.daily.run 与同一已绑定 PersonaAdmin，不开第二个业务账本或旧 AMF1。默认关闭，不自动运行/定时。注入式 transport request、connect、provider 和本机测试媒体回调仅供可信 synthetic 控制者；没有真实 HTTP/WebSocket driver、真实 credentials 或生产开关，不能把任意回调宣称为自动隔离网络。测试回调只拨固定 127.0.0.1，gateway socket 纯假帧。
- 新 _RoutedDialogue 基于 #235 既有 on_message/authorize/stamp、原 _event_op、QQConversation reserve/mark、QQInbox claim/finish 扩展明确单槽路由；已领取/未知/已发不重新生成、不退款。原生 commit 后先标原收据 done，再核对实际来源和授权后发送；没有 old-session 恢复回调。Web/QQ 同一普通来源与本机运行预算；私密会话活跃时拒收，外见证 guard；不让模型选收件人或授权。
- #239 独立 current-only 云适配：旧台账保留；显式 /cloud 或可信宿主确认 PC 在线精确 False 才选择合成云，未证实离线、本机失败、超时、未知 PC 不自动转云。请求只有固定旧规则与本条用户原话，不进入历史/persona database/其他源；无真实云。每次有据的普通本机答复仍用共享人格。
- 普通文字先固定 seq1 回复；仅合成可信配置允许的显式 /voice（旧有界日文合成分段）或 /sticker 白名单 ID（旧 StickerCatalog）才有媒体；复用 build_media、QQTransport.upload+send(seq2)，上传成功不等于发出，上传后重新核对当前原生 Ref、用户权限及时间，已撤回拒绝发送；失败或不明不重试，不把 Live2D 表情当表情包授权。测试用固定静音 PCM 与假 SILK 封包（不可播放真实语音）及1像素测试PNG，真实音色、真实编码/收听、模型自主媒体仍待后续。
- #230 显式跟进由可信本机普通答复实际来源登记，独立原 Outbox、旧政策 UTC+8/16次、不设静默窗口/四小时冷却但保留30分钟最近活跃保护；仅显式单次 tick、无定时线程；真实平台接收回执证据来源绑定，未证用户听见/履约。生产多模型选择、路由切换/旧QQ owner 队列和实际批准属于后续，当前 synthetic 单一运行时固定。

## 验证与限制

- Windows/WSL 各40/40：本轮5项、#245/#235/#239/#230 联合。实际本机日用 HTTPS、同持久宿主两次开关、QQGateway 原 parser/IDENTIFY/RESUME 握手状态机注入假 socket、QQTransport 的 QQBot token、gateway、messages/files JSON 请求真实发送到本机 HTTP 假服务；模型/云/媒体生成全部合成，未连 Tencent。Web保存历史、后台修改统一人设后 QQ 的真实模型替身上下文读到同一源和人设，QQ普通回复亦能从 Web 原生库查看。
- 文字/显式语音/表情的实际 fake HTTP 回执、固定 msg_seq 和原消息 ID；合成 voice acceptance 独立于听见状态。源在上传回包后撤回，只有文字发出、媒体不再发送。重启已领取/送达/不明及原 receipt 库中已处理旧 fixture ID 均不复发；private/旧会话拒收。实际旧14扣次保留→一次显式云第15次→独立确认PC离线第16次→第17拒，本机失败且在线未知不自动fallback、台账不退款/重置，合成云payload不含旧Web记忆。
- 主动 followup 最近活动先正确拒发，到合成31分钟后才实际(fake)发一次，旧Outbox防重，云台账未扣。没有复用真实/迁移前账户或队列、未真实发送任何 QQ 消息、真实模型/声音设备/API/费用/外部网络均0。假平台回执不是实际用户收到消息或听感。
- 命令：python -B -X utf8 -m unittest -q tests.test_web_component_persistent_qq249 tests.test_web_component_persistent245 tests.test_web_component_qq_dialogue235 tests.test_web_component_current_cloud239 tests.test_web_component_qq_proactive230。未重复整仓，由主控联合验收。

## 断点与下一步

- 新宿主+QQ仅 synthetic fixture 验证，明确真实生产 transport/签权、旧 inbox/receipt/outbox/daily 独立封存同 owner 审计、真实 PC在线探针、实际模型路由和云额度状态、旧队列恢复策略，以及真实QQ账户和手机媒体验收须后续用户权限。#247 F3不自动给QQ许可，不恢复任何旧 uncertain/spent，不采用第二份空预算代替。
- 自动媒体意图（原 #181）、真实 SILK 语音听感、本机配音及云请求的真实提供方连接仍未接生产；本轮只是固定协议/来源/持久去重闭环。
