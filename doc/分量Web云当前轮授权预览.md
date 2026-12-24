# 分量 Web 云当前轮授权预览（#267）

## 为什么单独做

电脑可以离线，用户仍可能希望由云端处理眼前的一条文字及其日语朗读。当前 s5 日用候选默认只选择可证明的本机/PC Bridge 模型；本机报错、超时和未知在线状态不应自动转付费。

旧正式 Web 的 `open_live_service` 使用 `_UnlimitedBudget(RequestBudget)`，明确不打开次数账本，不是有效硬门禁。旧供应商控制台预算或曾经的一次试用，也不能自动证明新 s5 常驻调用的许可。QQ 的 UTC+8 每日 16 次是独立授权，不得借给 Web。

## 合成协议

- `ComponentWebCurrentCloud` 默认文字、语音均关闭，仅接受明确的 synthetic fixture 配置及固定 `FixtureHTTPSProvider`。该收发器实际只连 127.0.0.1 的指定 TLS 测试端口、使用显式测试 CA，不接真实供应商 URL、Key、任意回调驱动、代理、跳转或重试。
- 使用已有真 `RequestBudget`（不是其 no-op 子类或 QQ 账本），同一个持久日/月 UTC+8 文字与语音尝试限制。不另开信用额度；`WebAttemptJournal` 仅是独立合成尝试去重及计数下限，绑定 pair、node、账本位置/身份/限额、固定 model/host 和可信机主。执行前写入操作散列，先提交既有账本的一次占用，再运送正文。取消、未知回执、失败都不退回、不自动重试，跨重启/日期仍保留操作终态；账本被替换、计数回退、无票据或次数耗尽均拒绝。这里是本地次数上限，不是金额或供应商账单承诺。
- 宿主建立已认证的 `WebCurrentAccess(owner,session,guard,permission_stamp,pc_online,confirmed)`。普通 Web、精确已登记会话、可信显式选择电脑离线云当前轮，且在线状态必须严格为 False；UNKNOWN、错误、断网推断、PC/QQ、私密均拒绝。空缺的机主授权不能由模型或浏览器正文填补。
- `review_text(access, op_id, prompt)` 产生一次短时（90s）审核票据，含本次准确原话、固定路由及正文 SHA，不拼装人格数据库、工作摘要、近期、RAG、日程、附件、视觉/音频，不收来源 ID、其他历史或工具指令。仅固定角色/双语静态规范 + 本轮用户原话。
- `execute(access,review)` 消耗精确票据。前置、扣账后、TLS POST 之前及结果返回/原生提交时，均重核权限、会话、PC 离线、同一原生修订及计数票据。新生分量回答只依赖本轮 user Ref，既有跨端撤回/旧同步规则继续适用；不触发长期巩固、后台模型或自动外发。
- `review_speech(access,index)` 只接受本控制器同会话刚刚成功提交的助手当前回复（有效 180s，源修订必须仍一致），取该分量真实双语拆句的日语原文，不能由用户提交猜测台词、任意 TTS 文本或中文。每句需独立批准且仅一次，独立语音开关、不自动读出。送实际固定 voice 及该句原文，复核后只收内联有界 PCM/WAV，不请求供应商结果 URL。不保存 WAV；宿主真实接入时，音频返回给浏览器和播放期间仍需 #240 的权限/来源复查及 stop 生命周期。
- 合成测试分别核对 `qwen-flash + qwen3-tts-flash/Maia`、`qwen3.8-flash + qwen-audio-3.1-tts-flash/longanhuan_v3.1` 旧有协议形状，绝不自动切换模型。后者不是新的真实授权或价格确认；实际启用须单独审核模型明确性、应计单位、预算和收据。
- 可信宿主须在新轮次、路由变化、退出、进入私密、撤权时调用 invalidate，取消活动并清理当前源/票据；此版本仅独立接口，未挂日用生产路由或设置。

## 验收

执行 `python -B -X utf8 -m unittest tests.test_web_component_web_current_cloud267 tests.test_web_component_current_cloud239 tests.test_web_component_cloud_evidence262 -v`。Windows 与 Ubuntu WSL 各 31/31，合成 HTTP 请求经实际回环 TLS，确切消息数组和日语片段在测试服务器核查。合成音频为固定全零 PCM，仅验证协议解码，不是任何声音生成或听感验证。常驻真实 Web 权限、服务开关、专用凭据、总额/次数对账、源和尝试账本独立持久见证、真实服务器和播放门禁须另验；不把本机同时恢复次数账本+尝试 journal 的情形当已保护。
