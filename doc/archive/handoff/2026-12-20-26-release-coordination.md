# 2026-12-20 · 日常候选与三路开发统筹

状态：已完成

## 任务与基线

iRem 委托云朵统筹。三位原生 gpt-6.2-astra 子代理，均为 ultra；feat/plan-history，起始 1832260，接手时 Git 暂存、未暂存、未跟踪均空。承接 [#21](2026-12-20-21-release107.md) 及 #22–25。按[需求表](../../需求规格说明书.md) Q23–26、Q33–34、Q60–66 和首验故事排序，保留既有工作，不启用付费服务，不提交推送。

派工前粗估沿用 P0–P11 等权工程成熟度，依次 90、92、55、85、78、72、88、60、47、56、64、60%，平均 70.6%，约 71%。不是工期/覆盖率，P9 不是生产云完成度。现有本地资料足以先收口旧候选、并行打磨桌面和手机，不因局部通过人为加点。

## 改动与决定

- 第一条线保持 .106 现场默认，查旧证据后仅补跑 .107 所缺的冲突，不重复占用设备。普通与冲突完整本机证据写入[日常包](../../Windows-日常候选.md)、[门禁](../../First-story-local-gate.md)和[速览](../../项目开发路线图.md)。旧包、默认数据和冻结的 75 份源码未修改。
- [#27 桌面](2026-12-20-27-desktop-talk.md)区分合成加载、首段合成和输出故障，失声可重试，同句不重复提问。下一版隔离补丁专项 15/15、隐藏 Tk 交互通过；不是声学延迟改进。[#28 Pocket](2026-12-20-28-pocket-recovery.md)区分已保存草稿、已发但回执未明和仅删本机副本；宿主 JVM 37 项断言 + 864 组合等价，本机真实业务进程完成丢回执重启/核对，不是实体手机实测。二者均未混入 .107。
- 旧交接 #17–20 按规范原样归档、更新索引与链接。主控后续已开 [#29 桌面 .108 独立包](2026-12-20-29-desktop108.md)、[#30 Pocket 独立包](2026-12-20-30-pocket-recovery-lab.md)、[#31 主动建议](2026-12-20-31-p8-closure.md)，各自单独验收。

## 验证与限制

- 前批普通回放 build/regular107b.log：完整 JSON 四项全部通过，.107 模拟器 283.7 秒、同库 DPAPI 恢复 0.1 秒、75 份源码一致，旧日志未单独记录 shell 退出码。更早 build/regular107.log 有一次 Android UI dump 失败，保留且不当作通过。
- 本次项目 Python 运行 python -B -X utf8 -m tools.first_story_gate --daily-candidate --isolated-emulator --require-daily --conflict，退出 0。Android/Windows 423.0 秒 + 同库恢复 2.9 秒。普通及冲突均为同组 .107 内包/管理器、两 ABI APK，四步全部通过。冲突两条独立证据各出现一次：同日保留、异日起草时不自动写；同日删本地稿后冷启空，电脑无额外修订。丢回执无重复写、晚到音频回执失效、撤回不因旧快照复活，非关联控制记录保留。
- 原日志 build/release26-conflict107.log 保留，PowerShell 捕获时末尾中文免责列表转码受损，不能把整行当作可解析 JSON；返回码、布尔、四步对象、两条英语里程碑完整可核。build/release26-qualification.json 摘出可核步骤与五件实际 SHA-256，并另列未验边界；普通/冲突日志 SHA-256 分别 bccb1afe649b9482218f8767fe977916fa40ef67c18bae4337410426f8d5d078 / 4a648addf49ab9e5d2b6a6941f12dbee77704ec93d53c032f33f3bdf560f4c20。用户可用的外包 build/windows-local-candidate/Amadeus-Windows-Local-0.1.0-preview.107.zip，SHA-256 e68a8c44dfb84430130a12f818c812c12ab9205acba6fdc855dfaed317eb9a38。
- 只用离线合成 LinkClean、无声 F1；结束核查受控进程 0、5231/5616/5617 监听 0、此次 AVD 临时目录 0。实体机本版、真实声学、锁屏后台、电脑关机移动网上的独立主节点及生产恢复仍未验，production_ready=false。
- 原树整仓首次 582 项中 580 通过、Linux FIFO 1 项跳过、旧本机演练服务的 404 兼容测试 1 项偶发 WinError 10053；随后原树单独跑同项通过。原行为与 404 在读 POST 正文前关闭一致。独立补丁 build/release26-legacy404/legacy404.patch 仅为旧回环演练的两个配对路径排空已有界正文、仍返回 404；不扩大权限或更改正式源码。实测源码差异可应用，原/新正常请求和三项范围契约合计 5/5，隔离版既有配对测试 4/4。补丁 SHA-256 1f4afe3ca8f969ae536944ab49fa4bf25046c8d2d28eb67ba2cdc8755d039c4e，并未进入 .107。原树再跑相同 python -B -X utf8 -m unittest discover -s tests -v，582 项中 581 通过，1 Linux FIFO 按平台跳过，94.811 秒、退出 0（build/release26-unittest-repeat.log）。不能因此排除首次的偶发故障。python -B -X utf8 tools/check_docs.py 核 236 份文档和 66 决策通过；git diff --check、git diff --cached --check 通过。

## 断点与下一步

.107 本地双路线与三个首批交付完成；#29–31 接续，不切换现用默认。独立补丁尚未应用，整仓、文档和空闲资源均核完，本路无驻留进程，索引维护交回主控；真实听感、手机与移动网须以后按相应范围验收。
