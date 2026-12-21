# 2026-12-21 · Pocket 完整私密恢复候选

状态：已完成

## 任务与基线

- Dot 子代理；本机 2026-12-21、feat/plan-history、1832260。承接 [#36](2026-12-21-36-pocket-recovery-candidate.md)、[#42](2026-12-21-42-pocket-lifecycle.md)、[#45](2026-12-21-45-pocket-private-recreate.md)。同日 #48 无冲突；保留原源码、旧 APK 和并行文档，由统筹登记索引。
- #45 在无模型诊断构建证明真 Android 同任务重建以及读档差异；这一轮把同一修复合到完整普通连接版候选，再用真实未埋点 APK 做限定实窗。

## 改动与决定

- `build/pocket-private-candidate/Amadeus-Pocket-Private-Recovery-ARM64.apk`，526,566,094 字节，SHA-256 `46f6b3a089be22af7b602fe35d5600444b3a36cd307192a161fa17a4c7fae39f`；同目录 `Amadeus-Pocket-Private-Recovery-x86_64.apk`，525,599,426 字节，SHA-256 `d25f931081d6fe0f14e8628777ffe13def5a12cba5c3eba2e97ba62dcd334967`。
- 独立包名 `org.amadeus.pocket.privatenext`，versionCode 2 / 0.2-private-recovery-next，Android 11+。两 ABI 使用独立共用 v2 候选证书 `93b078c019711991ee0e93882dd76a34c7bcb60306c2ffec8eef34f0a3cec7aa`、同一 DEX，从冻结普通源码重编 4 Java + 8 Kotlin，恰好叠 #28 及 #42；未编入 #45 Engine 替身或任何诊断标记。候选身份不会覆盖普通 Pocket 或 #36，未读写原私钥，临时签名不保留。
- 保留内置 Qwen2.5 0.5B 离线文字/可信 USB 原端口、实际 PocketActivity 和应用内 LinkActivity。未引入第二份模型、联网功能或权限，只更换 App 标识与 DEX。独立对 #36 每 ABI 10 项 ZIP 内容做 SHA-256 对比，只有 AndroidManifest.xml / classes.dex 不同。资源表、两个许可、模型、四个各架构原生库摘要完全一致；日常两 APK 和 #36 两冻结包全体 SHA-256 均未变。

## 验证与限制

- 实测离线构建、v2 双包验签、16 KiB 对齐、实际成员对照、ABI/JNI、模型许可、INTERNET 仅原授予项、原入口和未导出的内部 Link，全部过。证据 `build_candidate.py`、`build.log`、`result.json`、`compare_contents.py`、`member-sha256-proof.json`。
- 完整 x86_64 候选实测退出 0：在新专用 LinkClean（API 37，5238/5628）原 Pocket 界面启动内置 Qwen 完成一条合成文字记录，当时未启动电脑桥、无 guest 默认路由/ADB 映射。进入私密并留一段未发合成输入，Home 后回收后台应用进程、用启动器回到同一任务；PID 变化、任务 ID 不变。第一屏仍是私密，没有看见普通历史或旧输入；配对、联机、改期及导出均不可用。只有明确点“返回普通”才重现原普通记录与原连接入口。证据为 `smoke_private.py`、`smoke.log`、`android-proof.json`。
- 本完整包测试没有埋点，不能从 UI 推断内部未读档或 Bundle 字段；原版与修补版的非空保存状态、未读普通日志、未恢复旧私密会话与完全新任务默认见 #45 独立对照。未重复 #36 丢回执、真实 USB 线或正常朗读，ARM64 仅构建验包、未触实体机或锁屏。模型只进行一轮合成离线文字，无真实资料/音频/外网/LAN/默认 ADB、无部署或提交。
- 独立复核专用 ADB/模拟器进程 0、5238/5628/5629 监听 0、临时 AVD 和打包/签名目录 0；两件候选验收后哈希未变。文档检查 254 份、66 项决策通过；git diff --check 和暂存检查通过。

## 断点与下一步

- 两件 APK 均独立可测试，默认和普通 APK 保持不变。需要实体场测时只用已授权 Android 11+ ARM64 设备、并装独立候选、只用合成样例，不卸载普通版、不动正式档案，并把真实 USB/听感等另行记为其本来的边界。当前不需用户操作。
