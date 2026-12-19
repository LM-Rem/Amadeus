# Amadeus

**开发交接**　Codex、Dot 或子代理接手时，先读 [AGENTS.md](AGENTS.md) 和 [交接索引](doc/handoff/README.md)。索引包含最近进度、交接模板与可复制的接手指令。

**本机图片问答**　启动 Ollama 后，双击 [Gemma 4 12B](Amadeus-Gemma.cmd)，点「选图片」预览一张 PNG，编辑问题后确认发送。成功后本机明文保存图片副本及问答。在「查原文」搜索“图片”即可回看或删除。[使用边界](doc/P1使用手册.md)

**本机模型对照**　[Qwen3.6 35B IQ2_M](Amadeus-Qwen35B.cmd) 和 Gemma 入口复用原来的本地对话和记忆，请一次只开一个。原入口仍使用 Qwen3.5 4B。原生音频仅完成[合成实验](research/personality/本机模型对照.md)。

默认使用 [kurisu-v3](amadeus/cards/kurisu-v3.json) 和固定声 F1。v3 强调平等交流、独立判断和轻微的害羞与嘴硬。仍可选 kurisu-v1、kurisu-v2 和 F1–F5。见[启动参数](doc/P1使用手册.md)与[盲评计分](doc/人格与认知系统设计.md)。

**人格 V4 试用**　关闭已开的客户端，双击 [Amadeus-Gemma-V4.cmd](Amadeus-Gemma-V4.cmd)。V4 优先回答混合语句中的实际问题。普通模式共用本机对话库，切回原 Gemma 入口就是 V3，不会撤销已保存的对话。

**原作语气研究版 V5**　[Amadeus-Gemma-V5.cmd](Amadeus-Gemma-V5.cmd) 为可选入口。V5 保留 V3 的利落，重做求证、关怀和玩笑的场景表达，依据见[原作日语小样记录](research/personality/原作日语小样研究.md)。不在运行时加载原作台词。两轮 Gemma 盲评中，V3 对 V4 为 6 比 2，V3 对 V5 为 4 比 4。[默认保留 V3](doc/人格与认知系统设计.md)。

**记忆回顾**　Windows 打开「记忆 → 记忆回顾」，按日、周、月、年查看变化，点击主题核对来源。也可在命令行输入 `/review week`。试试「明天有面试」「因为场地维修，所以改到后天」「面试为什么改期？」。详见[使用手册](doc/P1使用手册.md)。

面向 Windows 与 Android 的个人数字陪伴与研究助手。Windows 支持本机模型对话、混合记忆检索与固定声实验。[Android 预览版](doc/Android客户端设计.md)仅验证表现与问候，尚未接入完整对话或完成真机验收。

**经历时间线**　在聊天框输入「经历「北辰」：今天完成了第一版原型」。之后继续用同一标签，可在「记忆 → 经历时间线」输入「北辰」查看带编号的原文；更正用「更正经历「北辰」：那天完成的是草稿」。可用「关联经历「北辰」「港湾」：北辰的草稿用于港湾的评审」连接两件已有原文的经历。原文不自动进入模型。详见[经历记录边界](doc/长期记忆系统设计.md)。

**Amadeus 自我记录**　可发送「问观点「构图」：你会选左上角还是居中？」；之后从「记忆 → 自我记录」按标签对照她实际说过的内容。同样支持「问兴趣」「问承诺」；承诺条目只是可核对的对话提案，不会安排提醒或执行动作。

**本机日记预览**　「记忆 → 日记预览」按天查看明确记录的经历、角色发言及有出处的关注建议。默认不调用模型。也可点「生成本机反思草稿」用 Gemma 起草，和带编号的原文节选一起核对；不会保存草稿、追加记忆或安排提醒。终端用 /diary。

**回顾改期**　在普通对话中依次输入「明天有面试」「改到后天」「改到下周一」后，可问「面试原定哪天，现在呢？」或「面试改期前是哪天？」。同类安排有多项时，请带标签，例如「星河」面试原定哪天？详见[日程回顾边界](doc/长期记忆系统设计.md)。

**P5 表现预览**　双击 [Amadeus-Preview.cmd](Amadeus-Preview.cmd) 打开带原创机器人测试载体的窗口。日语朗读默认关闭，勾选后口型跟随本机合成波形。普通入口仍不显示测试载体。新工作区需先运行 `python tools/build_motion.py`。详见[表现设计与复测](doc/Live2D表现系统设计.md)。

记忆详情可「暂停召回」，保留来源和修订。Windows 另可用 `python -m amadeus --backup` 明确开启本机加密快照与增量记录，`python -m amadeus --verify-backup` 演练恢复。仅限同机同用户，使用前请看[恢复限制](doc/P1使用手册.md)。

用窗口「查原文」或命令行 `/find 片段` 查找本模式的历史问答。支持中日文短词、原句、翻页和按编号删除。检索结果不自动发给模型。

在已安装语音依赖的窗口里，输入框为空时用鼠标「按住说话」，等显示录音中再开口。松开后先核对本机转写草稿，按回车才发送。Esc 丢弃本次录音。私密模式禁用录音。

**打开 Windows 对话窗口**　双击 [Amadeus.cmd](Amadeus.cmd)，或在仓库根目录运行 `.\.venv\Scripts\python.exe -m amadeus.desktop --local`。勾选「日语朗读」后发送消息，Esc 停止输出。也可以用 `python -m amadeus.desktop` 进入离线模拟。窗口与命令行共用同一份本机记录，请一次只打开一个。见[使用手册](doc/P1使用手册.md)。

本机已有 Ollama 和 qwen3.5:4b 时，可运行 `python -m amadeus --local`。本工作区已配置可选语音环境，可用 `.\.venv\Scripts\python.exe -m amadeus --local --speak` 朗读日文。输入 /stop 停止，/transcribe 后跟本机音频文件路径预览识别结果。默认不开麦。见[语音依赖](doc/语音依赖记录.md)。

可试「明天有「星河」面试」「后天有「月光」面试」，用 /agenda 查看。可选本机 Ollama 向量检索，输入 /semantic on 后用 /search 查询。默认关闭，首次启用可能需要数十秒加载。见[真实模型实验与限制](research/retrieval/混合检索.md)。

在仓库根目录用 Python 3.13 执行 `python -m amadeus`。默认离线规则模拟，试试「你好」「怎么验证我的假设」「上一句说了什么？」。输入 /persona 查看角色，/lang zh 切换中文，/lang dual 恢复日中双语。回复时按 Ctrl+C 打断，输入 /quit 退出。普通对话保存在本机明文 SQLite。见[使用手册](doc/P1使用手册.md)和[人格实现](doc/人格与认知系统设计.md)。

从[项目方案](doc/项目方案.md)开始，或直接查看[六轮访谈的 66 项决策](doc/需求规格说明书.md)、[路线图](doc/项目开发路线图.md)与[验收标准](doc/测试与验收标准.md)。

普通模式默认从有限的中文句式提取饮品偏好和日期安排。试试「周五有面试」「改到下周一了」，再输入 `/agenda` 和 `/memory 面试`。用 `/source 编号` 查来源，`/auto off` 关闭后续自动提取。手动录入仍可用 `/remember 键 值`。`/forget 面试` 确认后同时删除来源和收到过该资料的关联问答。详见[边界与示例](doc/P1使用手册.md)。

## 在本机复核

已测 Python 3.13.5、SQLite 3.49.1，需 SQLite 支持 FTS5。以下命令从项目根目录运行，仅用标准库和合成数据，无需 API 密钥。大规模实验会临时占用磁盘，运行耗时受系统负载影响。

```powershell
python -m unittest discover -s tests -v
python tools/check_docs.py
python -m research.personality.scenarios
python -m research.personality.replay
python research/budget/estimate.py
python research/memory/probe.py
python research/clients/playback_probe.py
python research/retrieval/bench.py --rows 1000000 --ordered --late 50000
```

## 中文文档

|方向|内容|
|---|---|
|决策|[同类项目](doc/竞品与开源项目调研.md) · [技术选型](doc/技术选型报告.md) · [参考资料](doc/参考资料.md) · [ADR](doc/adr/0001-主写与客户端边界.md)|
|核心|[架构](doc/系统架构设计.md) · [人格](doc/人格与认知系统设计.md) · [长期记忆](doc/长期记忆系统设计.md) · [情绪与自主行为](doc/情绪与自主行为设计.md)|
|表现|[语音](doc/实时语音系统设计.md) · [Live2D](doc/Live2D表现系统设计.md) · [多模态](doc/多模态感知系统设计.md) · [UI](doc/UI与交互设计规范.md)|
|工程|[Windows](doc/Windows客户端设计.md) · [Android](doc/Android客户端设计.md) · [数据库](doc/数据库设计.md) · [协议](doc/API与通信协议.md)|
|运行|[隐私与权限](doc/隐私与权限设计.md) · [部署与运维](doc/部署与运维方案.md) · [成本](doc/成本分析.md) · [风险](doc/风险与应对方案.md)|
|实验室|[记忆](research/memory/调研与实验.md) · [百万行检索](research/retrieval/实验记录.md) · [中日语音](research/voice/语音技术调研.md) · [渲染与端侧](research/clients/渲染与端侧选型.md)|

开发约定见 [AGENTS.md](AGENTS.md)。私人数据与角色资产应存放在仓库外。没有绑定远端、自动部署或自动付费流程。
