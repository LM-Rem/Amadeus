# 2026-12-23 · QQ 常驻自主消息与个人跟进 #183

状态：已完成

## 任务与基线

- feat/plan-history b8738aa，保留已有未提交改动；接续 [#182](2026-12-23-182-qq-daily-release.md)。
- 用户明确选择开启自主消息和个人跟进：普通日程、明确个人跟进声明；只允许电脑本地 AI 判断，UTC+8 22:00–08:00 静默，每日最多 1 条，4 小时冷却，最近 30 分钟 QQ 活动静默；不允许付费 API。无需再次发送合成验收消息。

## 改动与决定

- 当前 #181 已上线，原状态和绑定保持。准备受控暂停、核对三项授权、重启并检查网关与 Web 健康；不改模型、协议、凭据、数据库历史或媒体权限。

- 19:33 受控变更：原配置 JSON 私有备份（未复制密钥）；首轮因命令末尾 CRLF 导致回滚，确认原服务和三项开关恢复后，用无 CRLF 脚本重试成功。仅启用 proactive-on、proactive-ai-on、proactive-memory-on。
## 验证与限制

- 两服务 active、QQ gateway ready、proactive.enabled/AI/memory 均 true、cloud=false、cloudQuota=null、voice/autoMedia 原样；inbox done7、主动计数为空。正确 Host 的 HTTPS 首页 200、匿名 session 401，错误 Host 421（原门禁）。
## 断点与下一步

- 未投递合成提醒、未主动触发模型；真实日用首次自主发送及长期稳定性尚待自然使用。后续可按需要撤销主动开关；无须重新绑定。
