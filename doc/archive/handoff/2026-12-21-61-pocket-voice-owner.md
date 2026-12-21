# 2026-12-21 · 固定 Pocket 候选双端单语音验收

状态：已完成

## 任务与基线

- Dot 原生子代理；feat/plan-history@1832260，暂存 0、已有未暂存 30、未跟踪 68。保留并行改动。接 [#60](2026-12-21-60-pocket-source-story.md)、[旧 Link 双向接续](2026-12-19-32-link-resume.md)、[旧 Pocket 统一入口](2026-12-19-33-pocket-link.md)及 [本机 .107 已验范围](../../First-story-local-gate.md#日常版复验)。
- Q33 的单主语音已有旧包证据，不归为缺失；本轮只补用当前 Windows 源码与 #48 冻结 Pocket 的同对象证据。看屏、通话、真实设备、移动网及数量/声学目标独立。

## 改动与决定

- 在 [现有冻结候选门禁](../../../research/clients/pocket_unified_gate.py)加显式 `--voice-owner`，沿用检查摘要、包身份、隔离 AVD/ADB 与界面控件助手；原门禁入口仍不自动走语音。Windows 使用真实 Session/Link/Bridge/Speaker 但仅静音接收器，喂给实包 LinkActivity 的是有确定句序和时长的合成 PCM；Android 使用实际软件 AudioTrack，不打开电脑音频设备。仅验收脚本与[首用说明](../../First-story-local-gate.md#当前源码与独立恢复候选)有本路改动。
- #62/#63 有各自交接；本路统一归档三条旧完成项并校正全部相对链接。

## 验证与限制

- `.venv/Scripts/python.exe -B -X utf8 -m research.clients.pocket_unified_gate --voice-owner` 退出 0。两份 #48 的摘要、v2 签名、DEX、ABI、16 KiB 对齐通过；只安装 x86_64，API 37 隔离模拟器。日志 `build/pocket-private-candidate/voice-owner-61.log`，包内流程 67.7 秒，不是接管延迟。
- PC 排空第 1 句、在第 2 句等待停止；收到手机接管时 PC 票已取消。实际内部 Link 页排空第 2 句、开始第 3 句；PC 主动收回时需等待手机归还，最终只补第 3 句，未观察到双端同时占用。旧手机排空/取音频帧均被拒，原电脑票/归还令牌不能再次使用。
- 同一实包随后验证切到后台停止、清掉共享文字且不计未播完句；断开隔离通道后清屏归还，恢复通道或显式重新配对不会自动重播。PC 切私密后手机停止、清屏、旧音频帧被拒；全程没有设备级录音或实体音频。独占 AVD、ADB、回环均已结束，其监听端口 0。
- 15 项既有手机协议专项、269 份文档／66 项决策、源码语法与 Git 检查通过。61–63 统一 Windows 整仓首次跑 617 项，615 通过、1 项按平台跳过、1 项旧 `test_p9_http` 接收严格 413 时出现本机 WinError 10053；单独复验原文件 2/2，不作整仓全绿结论。与 [旧 .107 交付](2026-12-20-26-release-coordination.md) 的 Windows 回环偶发同类，未改 P9 断言和产品安全边界。日志 `build/final-common-61-63.log` 与 `build/final-common-61-63-p9-http-recheck.log`。实际声学、实体 USB/蓝牙/锁屏、后台后系统通知、C2 百次/P95、多机移动网、Q33 的授权看屏/通话均未验收；未发包或更改启动默认。

## 断点与下一步

- 合成实包主路径及三路统一回归已收尾；本档证据仅支持本机源码和 #48 的专用模拟器，不替代 .106 现场卡。后续可独立复现 Windows P9 回环偶发现象，再补同版实体设备的锁屏、蓝牙及独立主服务/移动网测试；当前无需用户操作。
