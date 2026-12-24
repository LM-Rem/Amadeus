# 2026-12-24 · 分量 QQ 同轮自主媒体 #255

状态：已完成

## 任务与基线

- Dot 子代理，feat/plan-history，HEAD cb2dc4a。承接 #181/#249 原 QQ JSON 自主媒体选择与新 s5 同库日用候选；#231/#251 冻结包、实际 PC/ECS/QQ 未改变。与 #253 协调，在其开始修改前交回 #218 共享源码。
- 本轮完成的是显式合成宿主内的正常自然 QQ 消息到媒体送达协议，不启动真实模型/语音/QQ，不读真实素材、队列、内存库、凭据，不做任何远程/付费调用或部署。测试图片为 1×1 合成 PNG，PCM 静音及假 SILK 包仅协议测试，非真实音色/听感。

## 改动与决定

- 新增 amadeus/web_component_qq_media.py：可信宿主构造单轮 QQMediaTurn。复用原生 qq_intent 合同，模型在已有 ja/zh/face/motion JSON 同轮可返回 qq:{voice:bool,sticker_id:ID|null}。只暴露明确授权的逻辑 ID（最多32）与语音是否可选；先校验清洁图片字节并取 SHA-256，不附带路径、图像、收件人或任意参数。未选/格式错误/未知 ID 均无相应媒体，Live2D 独立 face/motion 绝不推导 QQ 媒体。
- web_component_evidence_reply.py 的 generate(...,qq_media=None) 特选 QQ 可信对象，仅当前 operation + LocalAccess("qq") 认可；使用同一 token 动态预算计入真实媒体指令，原本上下文与来源冻结不变。直连本机使用已驻留可信 GGUF digest 的固定 loopback /api/chat，原生 PC Bridge 使用已有 local_history_llm job + qq_options（同一 worker 添加一次提示，不重复附加），此次回复一次生成；无第二次媒体分类推理，无付费调用/跨云回退。普通 Web 未传参数，仍是原协议。允许的其他独立本地记忆选择能力不受影响。
- 回复实际 s5 原生提交后才形成短寿命 QQMediaReceipt，绑定 assistant Ref/文本 hash、operation、实际模型 identity、角色审核 rev、当前 owner 门禁与已授权目录特定字节。每次合成、上传、发送前重核；角色改版/权重变化/撤回/私密/取消/图像被替换均不把新媒体当旧证据发送。qq 不写入普通回忆、摘要或事实，不存回执对象/图像副本于原生组件库。撤回前已成功显示的 QQ 内容无法由本候选物理收回，迟到未发的内容禁止再发。
- web_component_persistent_qq.py 合成 SyntheticPersistentQQ(...,automatic_media=False,fixture_qq_reply=None) 仅明确打开且有真实授权资源的普通本机路线进入自主媒体；默认关闭。明确 /voice、/sticker 仍保留 #249 行为；电脑离线或 /cloud 仍 #239 限额单次当前文本，不带媒体目录及模型推理媒体参数。中文 text 为 msg_seq1；模型选择语音/图片任选或两者，按顺序 seq2、3。ACK 后由 #230 记录源绑定 transport 回执，平台已接收≠人已听到。上传不视作发出，任一失败/不明/撤回后不再发送剩余项或生成重试；旧事件原生去重与已花费16次限额保留。收到图片或语音前再次做轻量容量检查。无实际通知或后台调度。
- 新增 tests/test_web_component_qq_auto_media255.py 九项。修 #249 旧测试冻结初始秒造成并行 WSL 下源时间超过模拟时钟1s误判，改成实际递增时钟+模拟偏移，未改变真实主动跟进策略及其旧冻结包。

## 验证与限制

- 新增9测试：真正 HTTP fake Tencent + 原 gateway 帧解析，正常自然输入同轮生成唯一 JSON→文本+静音语音+白名单 PNG，观察 msg_seq1/2/3、实际 /files 字段、原生 assistant Ref 和已接受 media claim、Web同库读取及重启防重；未知 ID、缺省、不合法选项、默认关闭、显式云文本不调用本机媒体模型；角色 rev 变更/模型卸载/白名单 PNG 字节替换/源撤回后媒体被拒，旧用户/助手源不复活；#238 PC Bridge 原生 exchange 一次 job 且有效 digest/角色门禁读回，Web拒绝伪造 QQ scope；真实固定本机端口假 Ollama HTTP /tags,/ps,/show,/chat 元数据及一次 reply、同 budget 对账、普通 Web不传QQ提示、源撤回 receipt 失效。
- Windows：新增9/9；与 #249/#218/#238/#240/#235/#230 的最终扩展56/56（25.160s），git diff --check 通过。WSL Ubuntu 26.04：首次扩展55/56，失败是上述 #249 测试模拟时钟误差；单项重测过，修正 fixture 后同一目标组56/56（6.920s）。
- 本轮没有实际账号、实际 QQ 媒体 / API / provider 调用，未知实际模型产生媒体的自然选择率、真实本机 TTS 音色、手机听见/看到、真实目录规模下延迟。图片白名单逐个清洁哈希，目录上限32，日用真实目录应后续评估是否需要经审核的内容寻址缓存。QQ 当前宿主仍合成限定（marker + owner/app id + transport.live=False），不代表正式新源切换或旧队列获准续跑。

## 断点与下一步

- 候选源码已交主控进入 #257 综合冻结；旧 #251 ZIP 不变。下一步真实现网切换必须继续 #247 双端 F0→F3 和 #250 恢复见证约束，另外审批 QQ 账户、旧队列/永不重发回执、目录与正式入口。任何已认领/不明/已发/已花费项不可旧备份复活或自动续发。按既定权限另行真人验收；生产服务仍不动。
