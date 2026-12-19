# API 与通信协议 · v0 草案

## 本机管理与离线边界

Windows Session 的 center 请求携带 section、query 和 before，默认 timeline。支持 timeline、facts、graph、system，每页最多 40 条，下一页使用当前页尾编号作为排他上界。时间线按原文序号，修订按修订号，图谱按关联原文序号。返回值只在本机窗口展示，作用域锁定当前 provider，账本与备份按整库处理。管理操作拒绝私密。图谱只接受匹配已完成回执且关联写入前已有双方原文的记录。

maintenance 只接受 BACKUP、verify 和 index，分别调用现有加密快照、内存恢复演练、原文索引重建。界面删除主题发送键、预览时的修订号元组和关联数，执行时再次核对。失效预览需重新确认。PC 端没有把管理操作暴露给 USB 或模型。桌面陪伴仅切换视图，不新建播放器或独立会话。

手机独立应用没有网络接口。Kotlin 按代次调用 [CPU 推理](../native/pocket/pocket.cpp)，停止、模式切换或离开前台使本轮失效，迟到输出不可追加。普通模式每次只写入完成的轮次，私密上下文只在当前页面存活。独立记录不属于 PC 备份或 USB 同步范围。

## 已实现的 USB 回环协议

仅 `--phone` 开启 [Bridge](../amadeus/phone.py)，由 [UsbClient](../clients/android/link/org/amadeus/preview/UsbClient.java) 经可信 ADB reverse 访问 127.0.0.1 的 38194 端口。独立于后文云端草案。每个连接一次请求。请求为四字节大端长度及 UTF-8 正文，最多 12500 字节。前四个制表符分隔本次连接码、操作、版本或代次、事件 ID 和文本，消息正文允许制表符和换行。响应依次为同格式的状态、版本、文本和单独长度前缀的 PCM16 小端单声道 44100 Hz，非音频响应音频长度为零。

- sync 传已知版本，首次为 0。每秒查询一次，same 保持，snapshot 仅在更高版本时完整替换最近 12 轮及最多 20 条未暂停的近期安排。版本限本进程，重连从 0 开始。私密、断连及离开页面清空视图，删除和私密切换先暂停共享。手机不发送管理、删除、工具或付费请求。
- send 携带当前快照版本和 32 位十六进制随机 ID。Session 串行复核版本后调用同一 Chat，写完再发布，result 按 ID 查状态。pending 表示排队或生成中，done 为普通完成，readonly 为不写库的回忆结果，failed 或 stale 需核对。相同 ID 和正文重复提交只返回状态，正文不符 conflict。删除后重试不能重建消息。手机没有自动重发，服务重启后 unknown 需先核对记录。
- audio 仅合成指定当前版本最近回复的日语首句，超过 240 字或合成结果超过 45 秒拒绝，生成后重新核对版本。take 等电脑输出停止才授予手机新代次。beat 约每 500 ms 续约，release 在音频释放后归还。电脑租约 4 秒，手机按本地请求发出时刻计 2 秒，由独立线程每 50 ms 检查，过期停音并清口型。迟到回复不能延长已过期租约。电脑的回环服务负责本机续约，看门狗在服务失去心跳后取消播放器票据。此版本没有将声卡已播进度回写为共同记忆。

## 本机日程和接管演练

Windows Session 在普通模式接受 agenda，返回当前模式的近期安排列表和暂停主题集合。按北京时间的计划日、主题排序，只取有已交付原文的最新修订，取消、过期及手动覆盖后不回退。手动查看显式 include_muted 并标示暂停，默认查询排除暂停项。私密模式拒绝。

[Coordinator](../amadeus/handoff.py) 是单会话进程内实现。设备集合由可信 Core 提供，租约对象只在本进程使用。request(target, expected_epoch) 成功表示已受理，旧主有效时冻结新轮、派发和续约，仍收最后进度。旧端应先对当前凭证执行 Speaker.stop_and_wait(ticket, timeout)，等待输出函数返回并另行确认动画停止，再调用 stopped(sender, epoch)。超时或旧票返回 False，不能据此确认。旧主确认或单调时钟到期后才换代，失联只保留最后确认游标。过期且没有接管申请时无主，重新申请必须换代。

begin 开新轮，dispatch 从 0 毫秒连续登记句子，末句标 final。accept 单独核对发送端与事件内设备，按 event_id 去重。speech.finished 只接受末句终点，speech.cancel 可在句中关闭。receipt 给出完整句编号和实际确认的毫秒，未完整句可由上层选择在新轮重派。回执不改写聊天历史。协调器状态随进程退出丢弃。USB 模式在协调器之外实现连接码校验、设备失联自停和播放租约，逐句进度回执与持久重放尚未接入 USB。

Windows Session 的 picture 请求携带用户确认的问题和预览 PNG 字节。仅普通模式的本机 gemma4:12b-it-q4_K_M 接受。请求只含系统规则和当前 user 消息，images 传一张 Base64 图片。通过日中校验并提交后返回 line。图片短列表可用纯汉字，纯数字要求两侧相同。失败或提交前取消不保存，取消不保证中断已发出的本机计算。find 的 Episode.picture 表示是否有副本，view_picture 接收历史序号并重新核对模式，picture_data 返回序号和副本。私密拒绝两类请求。

桌面与命令行共用本机模型白名单。仅在 --local 下接受 --model，新增 gemma4:12b-it-q4_K_M。保持 8192 上下文、关闭思考、双语 JSON 与本机文本消息契约。Gemma 单独提示避免给日文加注音，后续仍校验假名和两侧数字。未改变工具或媒体权限，未增加模型下载与回退路径。

语音实验入口 Amadeus-Live2D-KurisuPilot.cmd 使用独立的本机 0.6B CPU 音色包，仍使用同一当前分句协议、打断和可见 F1 回退，不经 HTTP 发送声音，不改变既有音色路由。

默认角色卡为 kurisu-v3。固定声默认 F1。v3 的口吻提示由角色卡和场景组装，沿用 turns.card。仅本地 Ollama 双语的简短社交轮次选择单句 JSON Schema，ja 和 zh 各以句号或感叹号结束，正文各限 1–72 字符。明确详细偏好、匹配解释请求或一般研究对话仍走普通格式。模型请求失败不自动转云。历史场景组装与输出事件字段兼容旧卡。

Chat 与桌面 Session 构造参数 persona 指定本次会话的角色卡，沿用 turns.card 记录各轮版本。启动选项 --voice 只选固定声，不改变朗读授权。

明确的中日文日程问句走本机解析。带「标签」的标准日期问句精确匹配主题，缺失或暂停时不退回同类日程。当前日期查询未指定标签时最多列五项，再多则要求澄清。手动值保留手动记录标识。

桌面 Session.review 输入 (period, anchor)，周期取 day、week、month、year，anchor 为 YYYY-MM-DD 或空值表示今天。返回 review 事件，带锚点、左闭右开日期范围和主题列表，每项含键、说明与按写入顺序排列的修订号。私密模式返回 error。命令行 /review 使用同一只读投影。by_period 是可重建索引，无新增备份表。

改期与取消原因沿用 send、extraction.source、evidence。用户明确提供的短语从已交付来源提取，原文不复制到事实值。命中原因问句时本机作答并关联最新修订。自动提取关闭时不新增原因。

日程回顾沿用 Session.send 和现有中日分句格式。本机识别明确的中文历史日期问句后跳过向量检索、模型请求与额度预留。普通模式将回答引用的历史与最新修订写入 evidence，沿用旧修订上下文过滤和主题删除级联。无可核实记录时不猜日期。私密模式不读持久日程，不写证据。无需数据库迁移。

表现控制器 [ABI v1](../native/performance/motion.h) 使用归一化单声道 float32 输入，波形时长上限 120 秒，曲线步长 10 ms。elapsed 为单调经过毫秒，media 为句内媒体毫秒，-1 表示无播放位置。返回张口、微笑、眼睑开度、眉部、视线 XY、头部 XY、躯干 X 和呼吸。桌面 Session 可选 affect 通知仅提供本机表达状态，私密与普通状态独立。设备预测播放位置不直接转化为 speech.progress。

本机按键采集使用独立 HoldRecorder 实例表示单次按住授权，listening 通知设备已启动，recorded 通知关闭或失败。松开后不接收迟到帧，取消后丢弃缓冲。Session.pcm 输入 16 kHz 单声道小端有符号 16 位可变字节缓冲，处理后清空，输出仅为 draft，私密模式拒绝执行。只有用户另行提交 send 才进入会话与记忆路径。

时间线新增 episode_time 与 quote_links，分别记录请求时间和显式追问的来源。归档包含两表，全文索引为本机可重建投影。Session.find 输入片段和上一页末尾序号，结果第 11 项只判断是否可翻页。preview 按当前模式与序号生成包含原始 ID 集合的删除计划，erase 在写事务内重新计算并比对，拒绝过期计划、未完成写入及涉及自动提取来源的记录。私密状态不接受上述操作。

P8 日记预览。Session 的 diary 请求接受北京时间日期或空（今天）；返回同模式当前天最多 24 条显式记录投影、带原文编号的观察和关注候选。日记预览无持久副本、模型请求、后台执行或推送。另有显式 draft_reflection 请求，限 Gemma，本机临时发送最多 8 条来源节选；有效结果返回 reflection_draft（双语草稿及已校验编号的节选），不写入任何持久记录。

P3 自我记录。Session 的 self_view 请求接受（标签，上一页最小原文编号或空），返回当前普通本机模式和角色版本下的已完成发言、原问题、语言、显示编号及记录时间；不复制正文，不触发模型或权限动作。

复议使用 send，格式为 `复议观点「标签」#原文编号：补充陈述`。Inquiry.parent 指向所选的同模式、同版本同标签观点或复议。只在用户发送后读取选中分支，作为用户层 JSON 材料提供给本机模型，复用 quote_links 以内部 ID 绑定直接上游。拒绝未来、不完整、暂停、非观点及越界来源。写入沿用普通本机对话，撤销预览含派生复议，不增加归档表。自我记录与日记标注上游编号。

P3 自然经历。Session 的 threads 无参数，返回同名事件，按规范化主题映射至倒序 Evidence 列表。每项含 seq、stamp、text 和 report（topic、kind、pending）。pending 为空时仅展示，不更新跟进建议。限普通 mock 或 ollama，手动打开按原文重算，私密与联网模式拒绝。命令行对应 `/threads`。

threads 的 report 另含 part（未完成部分）、anchor（候选续句的起始原文编号）、action、person、place 和 reason。除 anchor 默认为空值外，附加字段默认为空串。续句仅供本机人工核对，推测与预计延期保持 pending 为空，不产生提醒或日程事件。

P3 项目回忆。已识别的具名查询复用 send，限 mock 和 ollama 普通模式。Chat 直接返回当前语言的回答，recollection 包含 text 与 sources。桌面收到 line 后另收 recall_sources 文本，含只读提示、记录编号、日期和来源原句，仅显示，不交给朗读。终端也打印同样的依据。无匹配证据时不返回来源，不自动改用模型。查询不写 turns、索引或账本，临时显示会随历史重载消失。未命中问法仍按普通会话处理，原日程提问规则优先。

连续追问沿用 send 和 recall_sources。仅成功且有来源的回忆建立进程内焦点，保存模式、主题、选择最早或最近、当前时间及来源的 seq 与内部 ID。每轮重验，最大间隔 600 秒，不备份、不同步。

P8 跟进预览。Session 请求 `followup` 无参数，事件同名，值为（Preview，空）。Preview 含 reason 和可空的 candidate，后者含 topic、part、sources（原文编号序列）及 stamp（最近相关时间）。终端 `/followup` 仅读取。桌面 `draft_followup` 接受（预览时的 candidate，share 或 invite），成功返回 followup 事件（Preview，日文｜中文）。旧 progress 和 curiosity 仅保留在历史研究脚本。

紧接一次 `rehearse_followup` 可传入（相同 candidate，模拟回应）。限一行最多 160 字，允许空白。返回 followup 事件（Preview，Exchange），含 opening、reply、mode、可空的 response。stop 停止，acknowledge 本机固定回应，listen 接住话题，answer 回答问题，explore 追问一个难点。任何下一条操作都会消费上一次的开场资格。起草和接话均在处理前后重查，来源变化拒绝，停止时丢弃，私密与联网模式不可用。模型仅用本机 Gemma，不发消息、不入库。

P8 日记新增 comparisons，最多四组当天与此前的同题回答对照。按当前模式、角色版本、完整观点问题匹配，在此前最近 500 条已完成观点提问中取最近同题，双语时比较中文。仅展示内容不同的节选与双方编号。此前回答不进入当天 sources 或生成草稿的模型请求。

P3 显式经历时间线。Session 的 experiences 请求接受（标签，上一页最小原文编号或空），响应同标签及最多 13 条来源用于 12 条一页的分页。条目含本机原文编号、北京时间、用户正文和是否更正；首屏另带最多 12 条可追溯的显式关联及另一端标签；只读当前模式的已完成记录。显式记录经 send 本机落库，私密会话不可读写，不进入供应商请求；不改变归档表。

P3 本地扩展。Session 的 mute 命令接受主题和布尔值，muted 通知给出暂停结果，detail 返回主题、修订、关联数量、暂停状态和备份状态。私密会话拒绝该命令。备份操作只提供独占命令行入口，模型不能发起。AMADEUS-WIN-1 使用四字节大端分块长度和 DPAPI 加密 JSON 行。增量按代次、连续位置、表名、操作及行值重放，删除只记主键。备份表集及字段顺序见[归档实现](../amadeus/archive.py)，恢复不接受外部 SQL。

Ollama 双语模式请求 JSON 对象，ja、zh 均为必填字符串，完整接收后检查假名、汉字和控制字符，再合成为一个双语组交给公共数字校验。此模式首组须等生成结束。检查只能挡住部分语言错误，不保证翻译准确。纯日语和中文仍直接传输文字分块。无上下文的简单问候、部分无证据回忆、相机操作和世界线亲历问题走本地固定回复，不产生模型调用费用。

Windows 窗口使用进程内 Session，单个后台线程独占 SQLite。发送、切换私密、转写、查看、纠正和删除通过队列串行执行，line 交付完整双语组，ready 表示可继续操作。取消标记在请求前、流分块及结束时检查，取消的半句不提交。界面停止与供应商取消存在时间差。私密模式拒绝持久记忆和转写操作。

本地实验新增 Ollama 适配器，仅请求 127.0.0.1 的 11434 端口 /api/chat。流结束需 done 为真且没有异常终止原因。明确日期可由 render 直接生成，复用分句校验、存档、来源和修订流程，跳过对话模型请求与费用预留。

Speaker.cancel() 作废旧的进程内播放凭证并返回新凭证。submit(ticket, index, text) 按轮内序号入队，旧凭证拒绝，等待队列最多 8 组。drained 只表示输出流已排空，unavailable 表示本轮输出失败。二者都不代表用户听到或同意。仅 USB 联机模式在外层接入跨设备租约。文件转写仅返回草稿，不构造 Chat 请求。

P2 沿用本地接口，Chat 可指定 lang 为 dual、ja、zh，命令行默认 dual，程序接口为兼容 P1 默认 zh。双语流允许任意分块，完整行解析成日文和中文，以全角竖线隔开。换行或正常结束触发校验，不猜补中断的半句。配对失败标记 failed，缺失账单仍保留预留。

P1 仅实现进程内 [Chat.send](../amadeus/core.py)。适配器按 prepare(messages) → stream(request, emit) 执行，先构建并检查请求，再入账，emit 只提交已打印的正文。状态 pending、done、stopped、failed。终端打印不能作为语音播放确认。暂未接入下方网络协议。

所有路径均为设计契约，尚未开放服务。HTTPS 传资源，WSS 传控制，媒体单独传送。会话前校验配对设备、账号、角色及能力范围。客户端不能指定别人的账号或自行签发租约。版本由 /v0 路径与握手协商。时间为 UTC 加原时区，播放游标为轮内媒体毫秒。

|接口|输入|结果与幂等|
|---|---|---|
|POST /v0/sessions|device_id、mode、private|会话 ID、权限、服务器时间，私密模式 ID 短期有效|
|POST /v0/sessions/{id}/turns|client_seq、event_id、文本或授权附件引用|202 与 turn_id，重放返回同一结果。相同 ID 不同正文 409|
|POST /v0/sessions/{id}/handoff|expected_epoch、目标设备、当前游标|条件更新，停旧端后发新 epoch，版本不符 409|
|GET /v0/sync|after、已处理撤销序号、limit|先发撤销和水位，确认后发普通事件，游标过期强制重建|
|POST /v0/memory/query|查询、as_of、known_at、用途|过滤后返回片段、证据、版本、有效期及是否可主动提及|
|POST /v0/memory/{id}/correct|expected_revision、替代陈述、有效时间|更正产生新版本，保留授权范围内的修订链|
|DELETE /v0/memory/{id}|请求 ID、明确范围|202 与擦除任务号，重复请求复用进度|
|POST /v0/grants/revoke|授权 ID 或当次采集范围|立即通知终端并废止待执行动作。终端本地先停|
|GET /v0/budget|账期|已用、锁定、固定费和可用额，禁止返回密钥|

控制实例与[语音设计](实时语音系统设计.md)一致。

```json
{"type":"speech.cancel","event_id":"evt-157","session_id":"session-demo","device_id":"phone-demo","epoch":4,"turn_id":"turn-23","payload":{"played_ms":1180,"reason":"barge_in"}}
```

- 会话控制流依次出现 lease.granted、turn.started、sentence.ready、speech.progress、speech.cancel 或 speech.finished。progress 只含 played_ms，cancel 另需 reason。字幕、合成和播放回执独立。游标只能非递减且不超过已派发的连续音频时长。未知类型拒绝，不执行动作。
- 服务端广播赋递增 server_seq，客户端按最高连续序号 ACK。重连按水位重发，入站按 event_id、设备序号去重，验证身份后再查幂等结果。关闭的 turn_id 永不重开。乱序结束、丢包和超时均只认最后可信边界。
- 对白字段为 sentence_id、ja、zh、speech_lang、intent、emotion、hints、media_start_ms、media_end_ms。提示仅接受白名单，表现端裁剪参数。语音中断时展示过的字幕可查，禁止把未播句解释为已说。
- 401 重新配对或换凭据，403 不重试，409 拉最新状态，410 已撤销，429 在限额内退避，503 降级。错误体仅含 code、request_id、retry_after_ms 和可显示的短说明。付费调用超时未知时先对账。
- 端点测试先使用合成用户。旧设备不能用新租约；同一条更正重试三次必须只生成一个版本；撤销之后离线端同 ID 重传不得复活内容。

Windows P5 本机角色窗独立于对话协议：临时 127.0.0.1 HTTP、可忽略的启动令牌，允许的静态资源有固定清单；pose.json 只返回有限的六个浮点数，顺序为嘴部开合、嘴角、眼睑、眼球 X/Y、呼吸。网页不能写库、发送请求给模型或播放音频，无法读取真实记录。F1 PCM 始终由 Tk 侧现有播放队列和本机声卡输出。私密时只提供中性姿态，断流的浏览器侧也会清零；这不是有声确认协议。

可选 CPU 角色声由聊天进程启动独立本机工作进程，通过匿名 stdin/stdout JSON 传递当前有界日语短句与 24 kHz 浮点 PCM；不套接字监听、不附带账户、历史或用户录音、不存合成 WAV。该进程本地校验转换产物，超时或资源不足明确回退固定声。合成中的 Esc 结束自有语音子进程并拒收旧波形，播放中的 Esc 沿用原输出取消票据。关闭应用回收子进程，不触碰 Ollama 或系统 GPU 设置。
