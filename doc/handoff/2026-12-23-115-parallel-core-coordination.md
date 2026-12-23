# 2026-12-23 · 四路核心系统统筹与集成

状态：已完成

## 任务与基线

- Dot，feat/plan-history，HEAD 9e25e5d；接续 #114。用户要求四路 GPT-6.2 Astra Ultra 并行。
- 四路并行；以 #114 为基线，协调接口及整仓验收。保留全部既有未提交改动，不部署、不付费调用、不读取真实私人数据或密钥。

## 改动与决定

- 四路原生 `gpt-6.2-astra` / `ultra` 并行：[116 双向同步](2026-12-23-116-web-real-replication.md)、[117 主动跟进](2026-12-23-117-web-proactive.md)、[118 长期记忆](2026-12-23-118-web-memory-enrichment.md)、[119 故障恢复](2026-12-23-119-web-recovery.md)。
- 主代理接入 `web_daily_live.py` 与 `web_live_preview.py` 的显式可选私域复制挂载（默认无监听）；现有公网边缘不提供节点复制。新增经过登录/Origin/CSRF 的 `/api/live/proactive`，在退出、撤权、私密开始、会话清理时回收本次启用状态。
- `clients/live_ui/` 日程簿增加本次跟进开关、暂停/恢复、回顾及卡片寿命；仅普通会话前台检查，不发系统通知。记忆溯源新增修订时间线、关联原文和稳定修订分页；来源变化、退出、私密、旧响应均不保留过期结果。
- 独立 ECS 日用启动在已有 flock 下检查业务库和同步账本状态，缺失/损坏拒绝；隔离预览仍生成自己的临时空库。改进合成预览 CA 用途，不绕过 TLS。公网 IP 边缘新增精确主动跟进 POST 路径，仍不开放同步或运维。
- 追加：[120 同次生成输入来源](2026-12-23-120-live-frozen-generation-context.md)（原 AMF1 wire 不变，生成期间改期/撤回拒绝保存）、[121 完整表现](2026-12-23-121-live-stage-motion.md)（本机真实角色十表情十五动作，旧 `smile`/无动作桥兼容）、[122 预览目录守卫](2026-12-23-122-preview-state-ownership.md)（新 v122 默认目录，不读取或改变旧目录）、[123 离线源码更新包](2026-12-23-123-live-update-bundle.md)（已锁定并双平台空目录验收）。
- 修复真实 Edge 验收发现的语音开关旧状态覆盖，以及后台日程轮询抢占面板手动点击。模型迟到回复按 Esc 后只显示文字、不再动表情或自动朗读；开麦、切私密、隐藏同样隔离迟到表现。关停等待已有 HTTP handler 结束再释放库锁。
- 保留 #114 所有既有未提交改动。无线上配置、真实数据库或付费服务操作。

## 验证与限制

- Windows 基线 `test_web_daily_live.py` 12 项（5 通过、7 Linux 限制跳过）；`test_web_ip_edge.py` 4 项（3 通过、1 Linux/Nginx 跳过）；新增 `tests.test_web_parallel_core_integration` 2/2 真实严格 TLS 回环，通过认证、CSRF/Origin 拒绝、普通日程修订/暂停/恢复、私密清除、撤权等。初次测试因预览 CA 缺少 Key Usage 拒绝，修正合成证书后通过，不放宽证书验证。
- 子代理阶段反馈：#116 Windows 7/7，真实日用 HTTPS 双节点隔离；#117 Windows 12（11 通过、1 POSIX 跳过）、WSL 13/13 含实际路由；#118 Windows/WSL 11/11 含 138 轮、跨页、撤回、旧游标 409；#119 WSL 10/10 含真实入口停机加密恢复和旧 Cookie 拒绝。最终以子记录为准。
- #120 Win/WSL26/26，WSL 既有日用23/23；#121 Node4/4，真实 Edge Core 10表情及15动作逐值观察；#122 Win9通过1跳过、WSL10/10；主控 WSL 组合42/42。Win 主控真实 HTTPS 3/3。
- 最终 r2 源码旧、新模型离线替身真实 Edge 整套均通过，`proactiveFollowupOk`、`latePresentationInterrupted`、`privateIsolationOk` 全真，外部请求/异常/真实付费调用均 0。中间发现浏览器用户交互/旧状态竞态与日程面板轮询冲突，修复后以真实点击复验，没有放宽 autoplay 限制。
- [#123](2026-12-23-123-live-update-bundle.md) 最终唯一路径 `build/live-update123/fd23f7c118da8f7a/Amadeus-Live123-Code.zip`，1,321,228 字节，SHA-256 `fd23f7c118da8f7af9a6f48efc7d5030621ce8f714aa3153222be5deb839bb62`；110 白名单文件 + 1 清单，Win/WSL7/7，独立重建逐字节一致、严格 TLS 空目录隔离进程验收，主控独立复核 SHA、ZIP CRC 与无敏感扩展。旧候选仅留历史。不含真实数据、角色素材、密钥或已有配置；不部署。
- Windows 整仓 `python -B -X utf8 -m unittest discover -s tests -v`：1296 项，60 跳过，12 个错误均来自既有 `test_web_successor_voice` 的 8 个测试方法固定 12 月 22 日、旧账本 fixture 取 12 月 23 日实际时间导致迁移拒绝；无其他失败。仅修改 `tests/successor_budget_fixture.py` 使合成旧账本与新账本固定日期一致，不改生产预算/迁移门禁。受影响的四个模块 `tests.test_web_successor_voice tests.test_web_successor_budget tests.test_web_successor_text tests.test_web_successor_read99` 最终 Windows/WSL 各 29/29。未重复执行另一轮耗时 684 秒的完整套件，不能声称单次全仓全绿；此轮已知错误完成针对性复验。#123 代码包不含测试 fixture，摘要不受影响。
- 合成数据仅限隔离本机，真机及付费验收暂缓。

## 断点与下一步

- 当轮 4 个 `gpt-6.2-astra` / `ultra` 及后续补缺全部完成；#120–#123 已封口。无常驻测试或付费请求。保留所有其他代理未提交改动，不提交、不推送、不改线上。测试工具及源码仍在工作树。
- 现场后续：用户暂缓独立 ECS/电脑配对和真实数据迁移、独立新代码槽试装及回退、手机移动网络与电脑关机、正式域名 HTTPS、新次代 API 声学/成本实测。下一批可独立完善电脑副本的真正离线模型对话、网页音频段间预取与更自然的长期自主反思；不以 #123 替代实际部署验收。
- 历史交接路径与旧索引暂留以保持其他代理尚未提交的记录和用户历史链接；本轮各子记录均已登记并更新。
