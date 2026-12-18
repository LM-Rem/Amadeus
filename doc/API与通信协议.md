# API 与通信协议 · v0 草案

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
