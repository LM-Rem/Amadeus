# 2026-12-23 · #189 QQ 每日额度正式更新 #190

状态：已完成

## 任务与基线

- feat/plan-history b8738aa，承接 [#184](2026-12-23-184-qq-daily-budget-main.md)。用户明确授权自主与云端各每日 16 次，取消夜间静默。旧状态与绑定保留，现网仍 #181。

## 改动与决定

- #189 已送达独立代码槽并逐文件验证；启动器只改变代码位置，私有状态目录、固定 QQ IP 和供应商网络、现有证书、旧配对和原金额预算不变。
- 整仓回归通过后正式切换：原业务6文件/4 SQLite、QQ 5文件/3 SQLite 私有冷备及逐散列、quick_check 核验。只初始化独立日额度一次，授权原固定云文字 qwen-flash，不迁移旧业务库，不开付费 TTS。首轮因健康状态在启动瞬间从旧 ready 跳到 starting，触发回滚；确认原服务与额度库完整，第二轮复用已授权原额度库且未清零或重建，等待新网关 ready 后成功。

## 验证与限制

- #189 Windows 与 WSL 独立冻结相同、空目录通过；WSL QQ 172项169通过3环境跳过；ECS 非 root 孤立导入与原服务 active。Windows 整仓 1561 项，1498通过、63环境跳过、0失败，412.872s；正式 #189 后两服务 active、QQ gateway ready/4s，首页 200、匿名 session 401，proactiveExtended=true，dailyCloud 16/0已用，原 voice/autoMedia/proactive/AI/memory=true，旧一次性 cloud=false，无人为发起真实 API 调用。

## 断点与下一步

- 正式上线完成；无需重启 PC Bridge。自然使用的首个付费调用、持续主动消息和日切实际效果仍待观察，不人为触发。回退代码须保留新额度库与新历史，不得以旧快照重置额度。
