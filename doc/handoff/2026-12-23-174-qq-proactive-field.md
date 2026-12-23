# 2026-12-23 · QQ 单次主动消息实机 #174

状态：已完成

## 任务与基线

- Dot，feat/plan-history，接续 [#173](2026-12-23-173-qq-voice-field.md)，保留未提交源码与本机语音分段优化。
- 用户明确批准向已绑定本人 QQ 主动发送一次合成日程提醒；不读真实日程、不启用常驻主动开关、不调用付费模型、不修改正式业务库。

## 改动与决定

- 使用隔离一次性 outbox，固定合成提醒、原 QQ 安全固定地址及本人凭据在服务账户内使用，仅一次发送，前置独占标记防重复。

## 验证与限制

- ECS 生产网关 READY、真实 443 ESTAB、Web 双服务 active；独立短命 systemd 单元，在既有 QQ 固定地址 TLS 与原模型 hosts/NSS 防护下，服务账户只读本人 QQ 配置和凭据，正式主动/云 API 开关均 false。隔离 `/var/lib/amadeus-qq174-probe` 独占 0600 once.reserved 和 outbox，先确认默认 disabled，启用仅此合成 candidate，单次 dispatch HTTP 200、receipt ok/sent、attempts=1；finally 禁用，隔离状态 sent=1/disabled，正式配置逐值一致。未访问真实日程、模型或修改生产业务库。18:56 用户确认 QQ 已收到；真实单次主动触达验收通过，不等价于常驻自主决策系统实机验收。

## 断点与下一步

- 已发送一次且成功回执，本人确认收到。禁止重用此次授权/重发旧事件。独立测试 marker 保留防止重复，正式主动行为仍关闭。
