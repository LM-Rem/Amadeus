# 2026-12-23 · QQ 单次服务器默认文字及候选判断 #187

状态：已完成

## 任务与基线

- Dot 子代理，feat/plan-history，HEAD b8738aa；续 [#185](2026-12-23-185-qq-daily-policy.md)。保留全部已变动及未跟踪 QQ 主线。
- QQ 明确选用且获授权时，仅用服务器固定模型/端点，Web 自己选的 PC/第三方供应商保持独立。不开云语音，不执行真实请求。

## 改动与决定

- `amadeus/web_daily_live.py` 的 `server.live_text.generate(..., server_default_guard=callback, qq_force_server_default=True)` 仅接受普通文字、排斥图片、QQ 本机媒体 sidecar、PC-only、私密上下文和非布尔强制位。服务器默认模型与固定端点来自既有服务器策略，不读取/改变 Web 选择、不触发自定义供应商；仅发送原有静态人格、双语规则与当前文字。原普通网页、私密网页及旧显式 /cloud 路由语义不变。
- `server.live_text.qq_cloud_decision(messages,cancel_event,*,server_default_guard)` 只接受固定两段结构，忽略调用方 system 文本；只交给固定端点一个服务端静态判断提示与一个白名单类别/至多 300 字候选。仅精确 SEND JSON 可作为肯定，其余非白名单、异常或上游失败不得获准。不会创建对话或使用历史、日程集合、对象 ID、图片或云语音。
- 两个新入口都在取得请求执行槽、确认未取消后，网络传输前原子调用资格/配额回调一次。拒绝、繁忙、取消、超时和未知结果均不重试，不退回其它模型。配额实现、PC 是否离线、候选撤销复核由上游负责，判断不具发送权限。
- QQ 对话元数据标记 stateless 且无历史来源；本地 FrozenInputJobs 守卫仍保守记录本地产生但**未发送**的版本依赖以保证撤回时不误保留。回退由上游不设置新标志或不调用新方法，无生产状态迁移。保留其他并行工作，未提交/推送。

## 验证与限制

- `python -B -X utf8 -m unittest tests.test_qq_cloud_route187 -q`：Windows 与 WSL 均 11/11。合成传输检查端点/两种模型栈、一次守卫/一次请求、无重试、超时/抑制、Web 设置不变、角色和当前文本严格边界、准确判断、旧路由与冻结依赖。
- 另并跑 `tests.test_web_daily_live tests.test_qq_core167`：23 项，Windows 16 通过/7 环境跳过，WSL 23/23。WSL 使用 `TMPDIR=/tmp`，无真实网络。所拥有的旧文件 `git diff --check` 通过。并行索引与整仓回归由主控统一做。
- 没请求真实模型、QQ、付费 API 或云语音；没有连接 ECS、部署、修改额度/设置/生产状态。模型实际判断倾向、日用触达、真实账单与长期效果未验。

## 断点与下一步

- 边界实现已冻结交给主控装配 #189，主控登记本记录。后续以当前普通消息和单候选的合成通道验明 PC 离线＋明确授权＋额度三条件，不能以模拟结论宣称正式启用。
