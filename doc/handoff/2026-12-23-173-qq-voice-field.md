# 2026-12-23 · QQ 真实语音验收 #173

状态：已完成

## 任务与基线

- Dot，feat/plan-history，接续 [#172](2026-12-23-172-qq-production-release.md)，保留所有未提交改动。
- 用户明确允许启用 QQ 语音、短停重启并用电脑本地 TTS 试听一轮；不启用付费、主动消息或第三者收发。

## 改动与决定

- 使用已经实测的 ECS SILK 和 QQ 网关；不更换身份、数据、生产代码或模型设置；仅切换语音权限。

## 验证与限制

- 历史真实文字、共享记忆已验。本轮短停双服务后仅 qq_control165 voice-on；两服务重启，真实 QQ READY / HTTPS 200。脱敏状态 enabled=true、voice=true、cloud=false、cloudQuota=null、proactive/proactiveAI=false，原 inbox done=2 保留。MediaComposer 确认 pc_only=True，无付费 fallback。未实际播放或上传新语音。

- 18:41 用户报告仅见文字。核对 LLM/TTS 均 pc_local，TTS voice=amadeus；真实 inbox/dialgoue done3、文字回执3。真实 ECS 0.4秒纯合成音 SILK 1217B，官方 `/files` 200、uploaded=true、srv_send_msg=false，未发送测试音，排除编码器/本地直传普遍不支持。不能从旧回执推定该实际语音失败点（没有媒体阶段回执）。
- QQ [官方发送文档](https://github.com/tencent-connect/bot-docs/blob/main/docs/develop/api-v2/server-inter/message/send-receive/send.md) 提示富媒体需要非空 content 占位；原 `msg_type=7` 缺失。修改源 `amadeus/qq_transport.py` 加空格，测试精确参数；冻结 #170 未变；部署窄兼容与脱敏诊断 `deploy/product170/qq_voice_compat.py` SHA-256 e11070cd5ccc57860d1770c7758e43870d7b649eb4d23c4c84d3b1ccf1faacdd，`tests/test_qq_voice_compat173.py`。保留旧启动器、兼容仅 msg_type7，记录请求/合成/编码/上传/发送阶段及数值状态，不读写内容、密钥或媒体，不扩大授权。Windows 14传输+10集成+3兼容测试全过；正式重启 QQ READY 与 HTTPS200。尚未确认真实语音修复，待一次复试。

- 18:51 用户报告 PC Bridge `bridge_job_error kind=tts type=TimeoutError: 本机音色超时`，网页 TTS 正常；ECS 日志确证两轮 voice requested、plan voice、TTS ValueError、wav missing、codec present，无上传，根因是本机合成超时而非 QQ 富媒体格式（不确定是冷加载22秒还是单次生成18秒）。源码预防优化 `amadeus/qq_voice_synthesis.py`、`qq_channel_service.py`：32 字以内优先句/从句、最多 8 段、逐段 pc_only，合成后合并规范 PCM；30s 上限，撤回/取消/失败不返部分、不重试、不付费。`test_qq_voice_synthesis174.py` 4/4 Windows，`test_qq_channel165` 10/10。未部署分段，保留当前可用版本，下一候选固化。
- 18:53 用户再次试播成功；ECS 同一服务日志确证 plan voice→synthesis wav→encode voice→composed voice→upload HTTP 200→send HTTP 200，原网页和日用双服务 active。真实 QQ 语音发出且本人确认收到。前轮超时仍属偶发风险，未保证听感或长稳。

## 断点与下一步

- 兼容修补已正式上线，真实文字+语音验收通过。不重发旧事件；分段优化已本机测试，尚未部署，正式下一版需独立候选/批准。下一步主动消息和表情包验收仍需权限/素材；不得自动开启付费和主动行为。
