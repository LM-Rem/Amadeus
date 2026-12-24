# 正式 QQ 媒体与个人跟进接管 #294

状态：已完成

## 任务与基线

- Dot 子代理，feat/plan-history cb2dc4a，承接 #181/#183/#189/#249/#255/#262/#285/#289/#290。#292 已冻结后经主控许可开发新候选；与 #293 共用唯一 PC hub。实际 QQ 收发、现场模型/声音、密钥、停机、服务部署与收费均未许可，全部隔离合成。保留其他未提交变更，未提交/推送。

## 改动与决定

- 新增 amadeus/web_component_formal_qq_features.py，沿用 _RoutedDialogue、QQMediaTurn/Receipt、原 QQGateway/QQInbox/QQConversation/QQProactiveOutbox、ComponentQQSources/Dispatch/ComponentCloudCurrent；不新增主模型、账本、回忆或配对系统。原 formal_qq.py 仅接原生命周期、固定现有 live config、READY闲时tick与可选 scope 发送边界。功能分别 owner Ed25519 签权并绑定原QQ已签grant digest/现有owner/有效期/可选批准UUID。自动媒体由同一个本机生成选动作；原voice必须固定同worker的 ComponentPCVoice(hub,voice)、短分段、已有SILK；图片必须旧私有 StickerCatalog（签定清洁内容hash、逻辑ID、原目录）且旧 cfg 许可。仅固定旧接收人，文字seq1、语音/表情seq2/3，来源/权重/角色/媒体字节与权限每次核对，上传不是发出、不自动补发。
- 恢复源授权主动与个人跟进：原 outbox 不重建或清除 attempted/旧owner/发送状态；UTC+8 cap16全天、不设夜间或4h冷却，保留30分钟最近活动防打扰。同原旧cfg allow_proactive/proactive_extended/proactive_memory，旧 outbox enabled 状态不擅改。旧Typed agenda、确切用户跟进命令（全角竖线，非冒号）、已有有据承诺；同源核对、撤回拒晚到，不凭旧聊天猜主动主题。READY并无入站优先时至多每60s 一个 tick；未另开AI自由决定/付费主动请求。媒体/跟进 grant撤回取消可能在途并禁止可选实际发送，保留另有原QQ授权的后续普通文字；cloud grant撤下单独撤付费。可选 egress thread-local scope 独立复核，Web会话独立。
- 云文字复用同一旧 DailyQQCloudBudget 精确16/日历史计数与 stable reply:op debit；独立 scope=current-text-cloud-only owner 签批（另UUID、旧model/host/path、fallback布尔），真实需另签专用Key文件地址与去外围空白ASCII SHA-256，原 cfg.cloud_daily true。SignedCurrentProvider 固定旧 endpoint、标准 CA/TLS、无重定向/重试/媒体/历史；已有 ComponentCloudCurrent 先扣次、真实POST边界再次核对取消/独立许可、Key digest及唯一请求，不退款；未知或PC超时不自动fallback，只确认PC离线或明确 /cloud。默认不安装此grant，不读Key，不借Web额度，不自动换 successor 或调用任何实际 provider。
- 新增 amadeus/web_component_formal_qq_features294_install.py 的 InstalledQQFeatures（OS固定根的 qq-features-294.json、qq-feature-grant-294.json、可选qq-cloud-grant-294.json，管理员所有权、固定hash/签名、既有原QQ config、私人清洁图片根、同hub）；离线工具 tools/component_qq_feature_grant294.py inspect/sign 使用既有加密owner私钥格式（本轮仅临时签名，不读真实身份）。与 #293 agent 协调实际两个显式命令 run-internal-qq-features / run-internal-web-qq-features：PC只原retention，无媒体/收费配置；云显式prepare_features与原独立voice/共享worker，mount后feature.attach before enable；所有默认文字入口不扫功能文件。具体操作与限制见 [正式QQ可选媒体与主动跟进](../正式QQ可选媒体与主动跟进.md)。
- 测试新增 tests/test_web_component_formal_qq_features294.py、tests/test_web_component_formal_qq_features_install294.py；仅对 tests/test_web_component_formal_qq285.py 合成模型增加可选 qq JSON，其他源码未改。

## 验证与限制

- WSL 最终联合18/18（14.432s，#294 4项 + #249 5项 + #255 9项）：实际 #280 合成签权和 #289 固定双端mTLS，#281 两冷备含原主动已用15、云文字14，#285 原四账本；原有主动第16条唯一平台 fake收据、第17条拒，云文字第15显式、第16确认PC离线、第17拒，不退款/刷新；同一个真实固定回环 fake Ollama 单次答复、text/short Japanese voice+白名单 sticker 真实 fake Tencent msg_seq1/2/3，两上传，合成静音 PCM 与假SILK协议，不冒称真人声音或真实图片。确切 QQ跟进用户原文形成源候选、真正跨端checkpoint sequence 前进；原件仍同SHA。撤权后已启可选动作禁止，独立普通QQ文字继续，旧云额度保持16。原有相邻覆盖撤回后的媒体不发、角色/权重/文件变化使媒体失效、旧ID/已发/不明不复读、未知PC不调用云。
- Windows 独立功能早版2/2（141.702s，修合成夹具全角竖线命令后全通过）；HTTPS实际适配的fake boundary专项1/1（0.215s）：固定已签endpoint/纯当前轮、before_post一次、恶意route/撤权/错Key均不POST，实际外网0；固定安装入口专项1/1（25.936s）：真实#290装配的临时管理员根替身、独立签权、旧cfg与catalog bytes、活 native mount且真实PC mTLS、同hub ComponentPCVoice、原 budget，同一个云 Key 路径刻意不存在，不在安装读凭据；cloud grant删除只撤云、feature grant删除撤可选；实际Tencent传输工厂替换fake且外部请求数0。最后 Windows #294/#285/#289 最终联合6/6（244.924s）通过，WSL已覆盖最终撤权代码。733文档/66项决策、链接与JSON通过（冻结前）。整仓由主控。
- 不曾调用生产 QQ、云付费 API、真实用户模型/TTS、实际SSH或实际部署；现实 PC voice/SILK依赖、手机QQ媒体收听/图片、真实公网/长期日用/付费使用仍待机主许可与现场核验。正式云调用逻辑可配置，但真实独立owner收费签权尚无且旧额度保护，不自动启。已接受的双域同时回退/离线未被对端观测范围仍是局限。现有 typed followup，不自动推断生活闲聊或复用旧助手的话授外发权限。

## 断点与下一步

- 源/测试已交主控#297冻结，不再改。先经真实旧writer退役/冷备/双端签批/实际账号恢复独立许可；明确是否启用媒体/个人跟进，真实云付费另行独立许可（默认 cloud mount manifest null）；再执行新显式 features 命令，先确认实际固定 worker声线、编码、旧账本用量和私有sticker目录。真机验收不复用合成批准、真实外发仅本人明确授权。若文件丢失或退回旧 checkpoint，保持关闭不恢复为空新账户。
