# Amadeus 代理交接

本页是 Codex、Dot 和子代理共用的入口。先看[仓库约定](../../AGENTS.md)，再按分支和主题找记录。日期相同也要核对分支、基线与工作区。记录中的建议不代表用户已同意下一项任务。

## 交接索引

新记录放在表格最上方。每条记录只登记一次，状态以记录正文为准。

|记录|分支|执行方|范围|
|---|---|---|---|
|[2026-12-20 · Live2D 角色窗构图切换](2026-12-20-91-live2d-framing.md)|feat/plan-history|Dot 子代理|适应素材、半身、近景与单窗边界|
|[2026-12-20 · Windows .102 对话恢复候选](2026-12-20-90-windows-recovery-candidate.md)|feat/plan-history|Dot 子代理|角色与朗读恢复、本地自检和回退|
|[2026-12-20 · 固定声失败后重试朗读](2026-12-20-89-fixed-voice-retry.md)|feat/plan-history|Dot 子代理|故障实票、完整轮日语与手动重试|
|[2026-12-20 · 聊天中恢复 Live2D 角色](2026-12-20-88-live2d-in-place-retry.md)|feat/plan-history|Dot 子代理|浏览器或素材故障后保留会话重试角色|
|[2026-12-20 · Windows .101 无设备语音候选](2026-12-20-87-windows-voice-candidate.md)|feat/plan-history|Dot 子代理|鼠标键盘插话交付、离线验收及回退|
|[2026-12-20 · Windows 键盘按住说话](2026-12-20-86-desktop-keyboard-hold.md)|feat/plan-history|Dot 子代理|主窗键盘暂态授权与草稿|
|[2026-12-20 · Windows 按住打断后说话](2026-12-20-85-desktop-hold-interrupt.md)|feat/plan-history|Dot 子代理|按住插话、播放止稳、无补录|
|[2026-12-20 · Windows 桌面对话候选](2026-12-20-84-windows-conversation-candidate.md)|feat/plan-history|Dot 子代理|独立安装、打断字幕与回退|
|[2026-12-20 · Windows 本机对话字幕](2026-12-20-83-desktop-live-caption.md)|feat/plan-history|Dot 子代理|主窗即时显示与私密隔离|
|[2026-12-20 · Windows 明确打断后发送新一句](2026-12-20-82-desktop-text-interruption.md)|feat/plan-history|Dot 子代理|本机文本插话、旧轮确认和草稿隔离|
|[2026-12-20 · Pocket 显式单回包试点入口](2026-12-20-81-pocket-single-pilot-entry.md)|feat/plan-history|Dot 子代理|独立候选、显式单回包和既有兼容入口|
|[2026-12-20 · P9 Windows 离线设备管理](2026-12-20-80-p9-windows-device-manager.md)|feat/plan-history|Dot 子代理|窗口注册、挂失、换机与公开回包|
|[2026-12-20 · P9 P30 备用机换机现场准备](2026-12-20-79-p9-p30-replacement-field.md)|feat/plan-history|Dot 子代理|P30 公共申请和独立 v3 合成试点离线准备|
|[2026-12-20 · P9 Android 10 备用机兼容候选](2026-12-20-78-p9-android10-device.md)|feat/plan-history|Dot 子代理|APK 解析定位、独立兼容核验|
|[2026-12-20 · P9 服务端独立撤销丢失手机](2026-12-20-77-p9-device-revocation.md)|feat/plan-history|Dot 子代理|离线授权撤销、保留电脑与资料恢复边界|
|[2026-12-20 · P9 原位设备单回包真机 Wi-Fi 验收](2026-12-20-76-p9-private-device-wifi.md)|feat/plan-history|Dot 子代理|实体 Android 原位密钥、同 Wi-Fi 合成改期与撤回|
|[2026-12-20 · P9 原位密钥单回包进入受限私域](2026-12-20-75-p9-private-device-bundle.md)|feat/plan-history|Dot 子代理|独立私域设备候选、隔离验收和可执行准备|
|[2026-12-20 · P9 单文件批准回包](2026-12-20-74-p9-approval-bundle.md)|feat/plan-history|Dot 子代理|公开材料一次选入、独立信任锚与回环核验|
|[2026-12-20 · P9 手机原位密钥接入合成 mTLS](2026-12-20-73-p9-keystore-mtls.md)|feat/plan-history|Dot 子代理|同 UID 接入、具名回环、合成读改撤|
|[2026-12-20 · P9 手机原位密钥配对前置](2026-12-20-72-p9-device-key-enrollment.md)|feat/plan-history|Dot 子代理|Android Keystore、离线人工签发与证书导入|
|[2026-12-20 · Pocket 私域试点前置入口](2026-12-20-71-pocket-private-pilot-entry.md)|feat/plan-history|Dot 子代理|独立候选、明确进入与沙箱隔离|
|[2026-12-20 · P9 私域 Android 选档与现场故障定位](2026-12-20-70-p9-private-selection-recovery.md)|feat/plan-history|Dot 子代理|同 Wi-Fi 只读定位、独立 APK 安全选档恢复|
|[2026-12-20 · P9 私域合成试点成对候选](2026-12-20-69-p9-private-trial-candidate.md)|feat/plan-history|Dot 子代理|非 127 专用服务与 Android 候选、隔离集成|
|[2026-12-20 · P9 Android 具名 profile 候选](2026-12-20-68-p9-android-named-profile.md)|feat/plan-history|Dot 子代理|独立真 APK：导入 profile、核对角色并合成改期|
|[2026-12-20 · P9 具名端点验收前置](2026-12-20-67-p9-named-endpoint.md)|feat/plan-history|Dot 子代理|回环具名 mTLS、账本与手机角色验收|
|[2026-12-20 · Windows 本地候选收口](2026-12-20-66-windows-local-candidate.md)|feat/plan-history|Dot 子代理|独立 Windows .99 安装、启动、回退与交付|
|[2026-12-20 · P9 手机改期包与 Linux 运维](2026-12-20-65-p9-editor-ops.md)|feat/plan-history|Dot 子代理|独立编辑运维、隔离回退与真 APK 成品验收|
|[2026-12-20 · P9 手机改期服务可移交工件](2026-12-20-64-p9-editor-bundle.md)|feat/plan-history|Dot 子代理|独立 Linux/Windows 合成编辑服务工件|
|[2026-12-20 · Pocket 改期冲突核对](2026-12-20-63-pocket-conflict.md)|feat/plan-history|Codex|修订核对与重新起草|
|[2026-12-20 · Pocket 离线改期原因](2026-12-20-62-pocket-reason.md)|feat/plan-history|Codex|草稿原因、来源、撤回恢复|
|[2026-12-20 · Pocket 日程与改期历史](2026-12-20-61-pocket-dates.md)|feat/plan-history|Codex|联机问答、来源与撤回|
|[2026-12-20 · P9 历史回执与账本隔离](2026-12-20-60-ledger.md)|feat/plan-history|Codex|跨账本拦截、后续写入、快照与撤回|
|[2026-12-20 · P9 改期回执恢复](2026-12-20-59-receipt.md)|feat/plan-history|Codex|断线核对与原定日|
|[2026-12-20 · P9 手机独立改期](2026-12-20-58-mobile-edit.md)|feat/plan-history|Codex|受限合成改期与重连|
|[2026-12-20 · P9 跨端合成日程改期与撤回](2026-12-20-57-p9-tls-agenda.md)|feat/plan-history|Dot 子代理|Windows 显式改期和撤回、Android 只读同步|
|[2026-12-20 · P9 Linux 试点运维交付](2026-12-20-56-p9-linux-ops.md)|feat/plan-history|Dot 子代理|独立 Linux 运维包、隔离生命周期与复建|
|[2026-12-20 · Android TLS 试点客户端](2026-12-20-55-p9-android-tls.md)|feat/plan-history|Dot 子代理|P9 独立真 App、显式 mTLS 与撤销重连|
|[2026-12-20 · P9 独立 TLS 试点包](2026-12-20-54-p9-tls-pilot.md)|feat/plan-history|Dot 子代理|P9 独立回环部署工件、TLS 与故障复建|
|[2026-12-20 · Windows 聊天窗布局恢复](2026-12-20-53-window-layout.md)|feat/plan-history|Dot 子代理|P6 主窗口显式布局恢复与防掉屏|
|[2026-12-20 · 真机与云试点前置门槛](2026-12-20-52-field-readiness.md)|feat/plan-history|Dot 子代理|P9–P11 后续准备及本机独立能力|
|[2026-12-20 · README 重写与首验故事闭环](2026-12-20-51-readme-first-story.md)|feat/plan-history|Dot 子代理|项目介绍、跨端本地验收|
|[2026-12-20 · Pocket 撤回日程草稿的重连短回路](2026-12-20-50-pocket-draft-revoke.md)|feat/plan-history|Dot 子代理|Q33/Q50 已撤销草稿、未撤销草稿与重连核验|
|[2026-12-20 · 首验故事的语音打断与接续](2026-12-20-49-voice-resume-story.md)|feat/plan-history|Dot 子代理|P4/P10 三句语音打断、跨端接续及整链恢复|
|[2026-12-20 · 首验故事本机接续与交付关卡](2026-12-20-48-first-story-gate.md)|feat/plan-history|Dot 子代理|首验接续、P11 成品资格与恢复|
|[2026-12-20 · 本机短视频感知与迷你陪伴](2026-12-20-47-local-video-mini.md)|feat/plan-history|Dot 子代理|P7 短视频手动确认，P6 迷你陪伴|
|[2026-12-20 · Pocket 原文撤回](2026-12-20-46-pocket-history.md)|feat/plan-history|Codex|双端普通原文撤销与重连|
|[2026-12-20 · Pocket 离线撤销核对](2026-12-20-45-pocket-clear.md)|feat/plan-history|Codex|Q33、Q50、M3 双端删除状态|
|[2026-12-20 · 普通聊天项目回忆](2026-12-20-44-natural.md)|feat/plan-history|Codex|Q42、Q45 自然经历检索与撤回|
|[2026-12-20 · 大库回顾与查询性能](2026-12-20-43-retrieval.md)|feat/plan-history|Codex|Q42、Q48、Q50 检索与重建|
|[2026-12-20 · 原文与后续修订](2026-12-20-42-evidence.md)|feat/plan-history|Codex|Q15、Q45、Q48 追溯更正和关联|
|[2026-12-20 · 成品功能推进](2026-12-20-41-product.md)|feat/plan-history|Codex|按需求规格补齐日常体验|
|[2026-12-20 · P9 本机授权与撤销故障恢复](2026-12-20-40-p9-restart.md)|feat/plan-history|Dot 子代理|P9 持久试验授权、故障重启与资料门禁|
|[2026-12-20 · 已安装 Windows 便携预览交付验收](2026-12-20-39-installed-live2d.md)|feat/plan-history|Dot 子代理|P11 实际本机 Gemma/F1/Live2D、版本与档案隔离|
|[2026-12-20 · P9 临时设备配对与能力撤销](2026-12-20-38-p9-device-pairing.md)|feat/plan-history|Dot 子代理|P9 Windows 许可、Android 设备与凭据时效|
|[2026-12-19 · Android P9 恢复与主权接续](2026-12-19-37-p9-android-recovery.md)|feat/plan-history|Dot 子代理|P9 Android 合成草稿、撤销与切换|
|[2026-12-19 · Windows 预览发行与真 Android 合成接续](2026-12-19-36-product-delivery.md)|feat/plan-history|Dot 子代理|P11 Windows 安装回退、P9 Android 合成链路|
|[2026-12-19 · 双端改期冲突处理](2026-12-19-35-pocket-conflict.md)|feat/plan-history|Codex|P9/P10 手机与电脑分别改期|
|[2026-12-19 · 日程跟进与改期失效](2026-12-19-34-agenda-followup.md)|feat/plan-history|Codex|日程主动跟进和撤回|
|[2026-12-19 · 手机统一入口](2026-12-19-33-pocket-link.md)|feat/plan-history|Codex|P10 同包离线、改期和联机语音|
|[2026-12-19 · 联机语音接续](2026-12-19-32-link-resume.md)|feat/plan-history|Codex|P4/P9 联机播放交接|
|[2026-12-19 · Pocket 草稿对账](2026-12-19-31-pocket-reconcile.md)|feat/plan-history|Codex|P9/P10 真实连接版重连、撤销与改期|
|[2026-12-19 · 单主迁移与回退](2026-12-19-30-primary-transfer.md)|feat/plan-history|Codex|P9 冻结、恢复与回退|
|[2026-12-19 · 双端离线同步](2026-12-19-29-offline-sync.md)|feat/plan-history|Codex|P9 离线队列、撤销和重连|
|[2026-12-19 · P9 单主同步回环骨架](2026-12-19-28-p9-loopback.md)|feat/plan-history|Dot 子代理|P9 回环开发、合成日程单写与撤销水位|
|[2026-12-19 · 离线体检入口与经历目录](2026-12-19-27-build-first.md)|feat/plan-history|Dot 子代理|P11 构建预检与 P3/P6 经历目录|
|[2026-12-19 · 原入口启动诊断与中日多轮恢复](2026-12-19-26-startup-journey.md)|feat/plan-history|Dot 子代理|P6 只读预检、P4 中日多轮与故障恢复|
|[2026-12-19 · 桌面多轮开口分账与恢复](2026-12-19-25-desktop-turn-budget.md)|feat/plan-history|Dot 子代理|P4/P6 多轮实际分账与可靠性|
|[2026-12-19 · 主动粘贴截图的临时问答](2026-12-19-24-paste-image.md)|feat/plan-history|Dot 子代理|P7 单次剪贴板图像预览，本机不入历史|
|[2026-12-19 · 应用内会前待办与草稿复核](2026-12-19-23-work-focus.md)|feat/plan-history|Dot 子代理|P8 本机可见建议、同源会前草稿|
|[2026-12-19 · 本机短文本临时问答](2026-12-19-22-document-preview.md)|feat/plan-history|Dot 子代理|P7 单份文本预览和本机一次问答|
|[2026-12-19 · 本机就绪恢复与语音边界](2026-12-19-21-local-readiness.md)|feat/plan-history|Dot 子代理|固定声 A/B、本地就绪诊断、持续会话|
|[2026-12-19 · 固定声冷首与双语合成等待](2026-12-19-20-voice-fastpath.md)|feat/plan-history|Dot 子代理|F1 性能诊断和本机双语语音实验|
|[2026-12-19 · 默认桌面语音链路量化与优化](2026-12-19-19-desktop-latency.md)|feat/plan-history|Dot 子代理|P4 桌面端语音实测和瓶颈优化|
|[2026-12-19 · 离线改期待接续](2026-12-19-18-offline-agenda.md)|feat/plan-history|Dot 子代理|手机离线拟改期与电脑单主复核|
|[2026-12-19 · 已连接时的跨端记忆](2026-12-19-17-connected-memory.md)|feat/plan-history|Dot 子代理|可信本机配对上的增量记忆；空导出防护|
|[2026-12-19 · 跨端记忆与工作侧栏](2026-12-19-16-unified-work.md)|feat/plan-history|Dot 子代理|离线合并、主动建议、多模态与工作侧栏|
|[2026-12-19 · 陪伴、独立手机与管理中心](2026-12-19-15-companion.md)|feat/plan-history|Codex|P6、P10|
|[2026-12-19 · 手机对话与同步](2026-12-19-14-link.md)|feat/plan-history|Codex|失联自停、手机对话、跨端同步|
|[2026-12-19 · 跨端接续](2026-12-19-13-transfer.md)|feat/plan-history|Codex|优先补齐功能与验收|
|[2026-12-19 · 完整雏形复评](2026-12-19-12-assessment.md)|feat/plan-history|Codex|复核 08–11、路线图与验收差距|
|[2026-12-19 · Kurisu 0.6B 本机训练](2026-12-19-11-kurisu-pilot.md)|feat/plan-history|Dot 子代理|Base 小模型、日语语料及可回退微调试验|
|[2026-12-19 · Kurisu 本地语音与显存](2026-12-19-10-kurisu-tts.md)|feat/plan-history|Dot 子代理|Qwen3-TTS 本机运行与可选集成|
|[2026-12-19 · Live2D、语音与本机对话](2026-12-19-09-live2d.md)|feat/plan-history|Dot 子代理|Windows 角色、F1、Gemma 集成|
|[2026-12-19 · 经历回忆](2026-12-19-08-recall.md)|feat/plan-history|Codex|P3 对话回忆和证据验证|
|[2026-12-19 · 自然开场与接话](2026-12-19-07-openers.md)|feat/plan-history|Codex|P8 隔天开场和多轮演练|
|[2026-12-19 · 跟进盲评复核](2026-12-19-06-followup-review.md)|feat/plan-history|Codex|P8 计分与开场时机|
|[2026-12-19 · 话题跟进](2026-12-19-05-followup.md)|feat/plan-history|Codex|P3、P8 跟进预览与评测|
|[2026-12-19 · 多轮经历回放](2026-12-19-04-narrative.md)|feat/plan-history|Codex|P3 自然表达与合成测试|
|[2026-12-19 · 自然经历与本地资源](2026-12-19-03-natural.md)|feat/plan-history|Codex|P3、P8 与资源核对|
|[2026-12-19 · 交接机制](2026-12-19-02-handoff.md)|feat/plan-history|Codex|交接流程、盲评复核、文档检查|
|[2026-12-19 · Dot 工作回填](2026-12-19-01-dot.md)|feat/plan-history|Dot 开发，Codex 回填|P2 V4/V5、P3 经历与角色发言、P8 反思草稿|

## 可直接发给下一位代理

> 请在 Amadeus 仓库接手。先读 AGENTS.md、doc/handoff/README.md 和相关记录，核对当前 Git 工作区。按我这次指定的任务继续，不要覆盖其他人的改动。每完成一个阶段就更新交接文档，切换、额度将尽或结束前写清断点和验证结果，最后给我记录路径。我的本轮任务是【填写任务】。

## 开工时

1. 读用户当前要求、项目方案、相关需求和验收条件。找最近同主题记录，沿“前序”回看必要背景。核对用户已作的决定和明确暂停的事项，避免重复索要已给的信息。
2. 在仓库根执行下列只读命令。记录起点，尤其是已有未提交文件。同一文件里也可能有多人改动，先看差异再编辑。接手时已存在的内容不能算成本轮成果。

```powershell
git branch --show-current
git rev-parse HEAD
git -c core.quotepath=false status --short --untracked-files=all
git -c core.quotepath=false diff --stat
git -c core.quotepath=false diff --cached --stat
```

3. 复制 [TEMPLATE.md](TEMPLATE.md) 为 `YYYY-MM-DD-NN-topic.md`。日期用本机日期，NN 为当日两位序号，topic 用小写英文和短横线。先写目标、负责范围、起点和第一步，登记到索引，状态写“进行中”。短任务也可以只写每节一句。无写入权限时把同样的交接内容返回主代理，由其落盘并注明来源。

## 进行中与换人时

- 每个独立阶段结束、关键决定变化、测试失败或即将交还控制权时立即更新当前记录。不要只把进度留在聊天里。记录最近一次成功操作、未完成操作、重试前需核实的进程或产物，避免重复启动、覆盖盲评题序或重复写入。
- 如有多个代理，分工时约定各自记录文件名和负责路径。每位子代理维护自己的文件，主代理统一登记索引、链接子记录并复核合并结果。单代理直接维护一份即可。换人后新建记录并链接前序，不改写前任结论。中断未留档时按 Git 和测试回填，标明推断及证据不足处。
- 只写必要的技术事实。不要抄录私人对话、逐题选择、模型输出中的隐私内容、密钥、账号或机器绝对路径。使用仓库相对路径。忽略目录下的产物写生成方法与用途，不能把本机存在当成随 Git 交付。

## 收尾时

1. 重看 Git 差异和未跟踪清单，分开列本轮、继承和并行改动。记录入口、用户可见影响、默认值、数据或权限变化、回退办法。行为变化同步维护[协议](../API与通信协议.md)与[验收](../测试与验收标准.md)，重大决定另写 ADR。
2. 从根目录跑下列命令和相关专项测试。分别写明本次实测、前任报告、未测原因与失败现象。不要把模拟结果写成真机验收。测试未通过时保留失败证据和复现步骤。

```powershell
python -m unittest discover -s tests -v
python tools/check_docs.py
git diff --check
git diff --cached --check
```

3. 更新状态为“已完成”“待接手”“待用户”或“受阻”。下一步须给出具体入口和成功判据；已收尾且无授权后续时写明停止位置。最后核对索引链接和内容，回复用户时附交接路径。不能因写交接而自动提交、推送、切换默认配置或新建定时任务。

文档检查会验证记录登记、命名、状态和必填章节。它无法判断描述是否属实，也无法发现完全没有创建记录的任务，主代理仍需对照工作区核查。
