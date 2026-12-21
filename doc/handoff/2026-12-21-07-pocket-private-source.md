# 2026-12-21 · 普通 Pocket 源码合入私密页重建保护

状态：已完成

## 任务与基线

- Dot 原生子代理，feat/plan-history@1832260；暂存 0、修改 52、删除 10、未跟踪 191。保留并行工作，尤其是 #82 的 PocketSync.kt 与 PocketPairing.kt；本轮由主控登记索引。
- 对照 Q30/Q34、[普通与候选身份](../archive/handoff/2026-12-21-71-pocket-package-compatibility.md)、[#42 保护补丁](../archive/handoff/2026-12-21-42-pocket-lifecycle.md)、[#45 原任务重建诊断](../archive/handoff/2026-12-21-45-pocket-private-recreate.md) 和 [#83 独立包](../archive/handoff/2026-12-21-83-pocket-field-candidate.md)。普通现行源码从 privateMode=false 后直接读取日志，修复仅在候选叠加。两份准确冻结普通连接 APK 以 #71 固定 SHA 核对，DEX 均没有该已验证的重建保护。

## 改动与决定

- 按历史补丁确切散列将保护合回 [PocketActivity](../../clients/android/pocket/org/amadeus/pocket/PocketActivity.kt) 与 [PocketPrivateRestore](../../clients/android/pocket/org/amadeus/pocket/PocketPrivateRestore.kt)。同一 Android 任务只保存一个模式布尔标记，先恢复模式再渲染/读取历史；私密不调用普通日志读者，不复原导出位置、私密文本、输入或连接。返回普通是显式动作；完全新启动仍默认普通。模型准备、生成与准备异常时仍表明私密；后台原本的取消、断连和清屏不变。
- [Android 说明](../Android客户端设计.md)标清“当前源码”非已发普通包。没有签包、更新、替换、迁移或更改默认入口。历史 Field83 辅助打包脚本仍限制原始输入，拒绝后来源码是预期；保留原补丁和冻结的 Field83 双 ABI，不试图在当前目录复造旧包。

## 验证与限制

- `python -B -X utf8 -m research.clients.pocket_private_source_gate` 退出 0。独立临时编译读取实际当前源码，Windows 本机 Android SDK 完整 4 Java + 8 Kotlin；D8 以 API 30 为下界生成生产 DEX，保护 helper 实际在 DEX。反汇编当前 Activity 核对 5 个调用顺序：先恢复再渲染／重载、先保存模式再读导出待办、导出门槛先于 Bundle 选择读取、重载经 helper、离页停 Pocket/取消后清私密。另运行 [生产 helper 合成约束](../../research/clients/PocketPrivateRestoreCheck.kt) 78 个断言，其中 64 个恢复组合；未把它们当成 78 个安卓系统场景。原有导出编译警告未修改。
- 验前和验后原封不动复核普通 ARM64/x86_64、Field83 ARM64/x86_64 与 #82 两个源码的完整 SHA。临时编译目录已自动回收。历史 #45/#83 的运行来自其特定包，本次没有启动新 DEX 的 Android 运行时，不宣称现场已换版本、实体机、系统内存压力或最低版本运行都验完；不重复整仓或冻结 Field83 场景。

## 断点与下一步

- 已确认的签名基准：[#71](../archive/handoff/2026-12-21-71-pocket-package-compatibility.md) 的原件签名报告为 `org.amadeus.pocket`、`versionCode=1`、单 v3 本地证书 SHA-256 `e7cacfc3…646e2`，本轮复核两份原件字节完全匹配。因此知道应匹配的公开身份，但不能仅从证书断定当前可用的原签名能力。未读取或搜索任何密钥，也未使用签名流程。
- **目前没有已验证可发布的普通覆盖更新路径。** [现有构建器](../../tools/build_android_preview.py) 给普通 Pocket 仍固定 `versionCode=1`；它没有提供高于原件的已验版本。只有后续明确批准，才在原包名、可验证的同签名和更高构建号上制作独立候选，再先用合成资料验证覆盖前后 UID、加密日志、草稿与配对编号。若不能证明同签名，就不覆盖、不卸载、不用 Field83 的另一个身份冒充更新。
- 文档检查 339 份／66 项决策、两处 Git 空白检查均过；临时编译目录为 0，源码补丁反向核对通过。没有在途进程、设备、日常资料、后台或用户操作。此轮只把保护合进普通源码。
