# Amadeus

面向 Windows 与 Android 的个人数字陪伴与研究助手。**P2 人格与双语文字原型**，暂无图形客户端和安装包。

在仓库根目录用 Python 3.13 执行 `python -m amadeus`。默认离线规则模拟，试试「你好」「怎么验证我的假设」「上一句说了什么？」。输入 /persona 查看角色，/lang zh 切换中文，/lang dual 恢复日中双语。回复时按 Ctrl+C 打断，输入 /quit 退出。普通对话保存在本机明文 SQLite。见[使用手册](doc/P1使用手册.md)和[人格实现](doc/人格与认知系统设计.md)。

从[项目方案](doc/项目方案.md)开始，或直接查看[六轮访谈的 66 项决策](doc/需求规格说明书.md)、[路线图](doc/项目开发路线图.md)与[验收标准](doc/测试与验收标准.md)。

## 在本机复核

已测 Python 3.13.5、SQLite 3.49.1，需 SQLite 支持 FTS5。以下命令从项目根目录运行，仅用标准库和合成数据，无需 API 密钥。大规模实验会临时占用磁盘，运行耗时受系统负载影响。

```powershell
python -m unittest discover -s tests -v
python tools/check_docs.py
python -m research.personality.scenarios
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
