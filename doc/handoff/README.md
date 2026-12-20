# 当前交接

先读[项目速览](../项目开发路线图.md)与[维护约定](../../AGENTS.md)。下表保留近期记录和原状态未结的旧断点。旧状态不代表任务仍在执行或已获授权。按分支和主题只读最近相关记录，必要时再查[历史索引](../archive/handoff/README.md)。

新记录登记在表首。超过 10 条近期已完成记录时，将更早的已完成记录移至归档并同步索引和相对链接。未结记录继续保留。每条只登记一次。

|记录|分支|执行方|范围|
|---|---|---|---|
|[2026-12-20 · .107 整合与验收](2026-12-20-21-release107.md)|feat/plan-history|Codex|日常包复验|
|[2026-12-20 · 语音长轮实测](2026-12-20-25-voice-load.md)|feat/plan-history|Dot 子代理|.107 验收|
|[2026-12-20 · 安装版记忆核验](2026-12-20-24-proof107.md)|feat/plan-history|Dot 子代理|.107 验收|
|[2026-12-20 · 候选首验入口](2026-12-20-23-gate107.md)|feat/plan-history|Dot 子代理|.107 验收|
|[2026-12-20 · 构建日常包](2026-12-20-22-build107.md)|feat/plan-history|Dot 子代理|.107 验收|
|[2026-12-20 · 跨端冲突与体验验证](2026-12-20-12-integration.md)|feat/plan-history|Codex|.106 后续|
|[2026-12-20 · 冻结证据查验](2026-12-20-20-replay-check.md)|feat/plan-history|Dot 子代理|误召回与证据|
|[2026-12-20 · 非回忆任务隔离](2026-12-20-19-task-intent.md)|feat/plan-history|Dot 子代理|误召回与证据|
|[2026-12-20 · 记忆误召回检查](2026-12-20-18-negative.md)|feat/plan-history|Dot 子代理|记忆理解|
|[2026-12-20 · 日程理解修复](2026-12-20-17-schedule.md)|feat/plan-history|Dot 子代理|记忆理解|
|[2026-12-20 · 日常候选与改期冲突](2026-12-20-64-conflict-gate.md)|feat/plan-history|Codex|统一交付复验|
|[2026-12-20 · P9 原位密钥单回包进入受限私域](2026-12-20-75-p9-private-device-bundle.md)|feat/plan-history|Dot 子代理|独立私域设备候选、隔离验收和可执行准备|
|[2026-12-20 · Pocket 原文撤回](2026-12-20-46-pocket-history.md)|feat/plan-history|Codex|双端普通原文撤销与重连|
|[2026-12-19 · 双端改期冲突处理](2026-12-19-35-pocket-conflict.md)|feat/plan-history|Codex|P9/P10 手机与电脑分别改期|
|[2026-12-19 · 经历回忆](2026-12-19-08-recall.md)|feat/plan-history|Codex|P3 对话回忆和证据验证|
|[2026-12-19 · 话题跟进](2026-12-19-05-followup.md)|feat/plan-history|Codex|P3、P8 跟进预览与评测|
|[2026-12-19 · 自然经历与本地资源](2026-12-19-03-natural.md)|feat/plan-history|Codex|P3、P8 与资源核对|

## 开工

核对分支、HEAD、暂存、未暂存和未跟踪文件，保留原改动。按[模板](TEMPLATE.md)新建 YYYY-MM-DD-NN-topic.md，使用本机日期、两位序号和小写英文短横线主题。登记为“进行中”，链接前序记录。无写入权限时将交接内容交给主代理登记。

## 进行与收尾

- 阶段完成、失败或暂停时写清结果、剩余进程、产物及重试条件。多人各自记录，主代理汇总。只记必要事实和相对路径，不写私人内容、凭据或机器路径。
- 按维护约定运行回归和文档检查，另跑 git diff --check 和 git diff --cached --check。区分本轮实测、历史证据和未测项。状态改为“已完成”“待接手”“待用户”或“受阻”，写明接手第一步与成功条件。
- 产品能力、默认入口或验收结论变化时更新速览对应行。具体经过留在交接，速览不追加逐轮日志。
