# 2026-12-22 · 浏览器同节点接续预验

状态：已完成

## 任务与基线

- Dot，feat/plan-history@ba7fe80，承接[本机 Web 语音](2026-12-22-19-web-voice-coordination.md)。沿用用户要求的四路免费原生 GPT-6.2 Astra Ultra。保持未提交变更与本机隐私边界。

## 改动与决定

- 只预验同一节点上两个浏览器会话；新端显式请求，原端先停止播放器、清字幕和口型，再交回原票。没有可信停播回执则不授予待接续票，不以等待时间猜测已经停播。按已确认排空的连续段落续读，不跳过未确认段，不重复写文字。不做跨分区实时保证。
- #25 把票据交接写入独立状态机，#26 集成 Web API 与播放流，#27 浏览器 UI，#28 实际双会话验收和第五阶段指引。
- 草拟合同（早期对齐后按实际修订）：POST /api/voice/handoff {message_id} 提出针对正播放同一回复的接续，返回 {request}；POST /api/voice/claim {request} 轮询返回 {status:"waiting"|"ready",ticket?,part_count?,index?}；POST /api/voice/lease {ticket} 返回 {stop:boolean} 供原会话播放期间短轮询；原端收到 stop 信号并实际硬停后明确提交 stop {ticket,handoff:true}；仅这一回执在请求有效时冻结最后已确认段与原会话。普通 stop 不授票。申请者取消可用明确的 POST /api/voice/handoff/cancel {request}。各接口沿用会话、同源和 CSRF；无后台自动接管。
- 任何手动 Esc 或退页先硬停本地，再撤权。原流程可安全回退；失联只记录中断，不把另一会话自动视为接管。仅回环合成音、独立库，无真实资料、真实网络改动、费用或部署。

## 验证与限制

- [状态机](2026-12-22-25-web-handoff-state.md) 9/9；[回环 HTTP](2026-12-22-26-web-handoff-http.md) 6/6，旧回归 17/17；[真实双 Edge](2026-12-22-27-web-handoff-ui.md) 原端关闭软件音频、清空字幕、Core 归零后才回报，新端从第 2 段开始，第 1 段未重播；Esc、迟到回执、断线或缺少停播回执均未触发新播。[双会话 CLI](2026-12-22-28-web-handoff-integration.md) 5/5。
- 整仓 909 项，908 通过、1 平台用例跳过，日志 build/phase4-handoff-acceptance/unittest.log；379 份文档及 66 项决策、Git 差异检查通过。双 Edge 使用虚拟无声输出，非实体设备听感或异网接续。

## 断点与下一步

- 本轮本地预验收尾，无模拟进程待操作。下一步按[第五阶段实机验收指南](../第五阶段实机验收指南.md)确认真实模型、实际音频、手机网络和独立主机使用范围；未经允许不开服务器、公网或付费服务。
