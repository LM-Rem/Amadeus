# 2026-12-21 · 普通 Pocket Connected 同签名隔离升级候选

状态：已完成

## 任务与基线

- Dot 原生子代理；feat/plan-history@1832260，保留已有未提交工作。承接 [#07 普通私密页恢复](2026-12-21-07-pocket-private-source.md)、[#05 普通升级门禁](2026-12-21-05-pocket-connected-upgrade.md)，既有普通双 ABI 冻结身份版本 1。
- 本人明确允许只用本机现有受控签名器制作隔离候选，不安装到实体手机、不部署、不外发。只查原构建器指定位置并导出公开证书以核对，与冻结两个 ABI 完全一致；未搜索其他位置、复制或导出私钥。

## 改动与决定

- 仅生成普通 Connected 两个已签**隔离测试** APK，包名 `org.amadeus.pocket`、`versionCode=2`（v1 的下一版）、minSdk 30 / targetSdk 36。输出只在新的独立目录，两个 ABI 均通过后一次性落目录，不覆盖旧 APK。
- [ARM64 测试候选](../../../build/pocket-connected-upgrade-candidate-v2/Amadeus-Pocket-Connected-Upgrade-v2-ARM64.apk)：SHA-256 `5630abcf05211f56a6e00597fdeb7ef813d1aa94541efca8db1d7d74f15dfca2`。
- [x86_64 隔离模拟器用候选](../../../build/pocket-connected-upgrade-candidate-v2/Amadeus-Pocket-Connected-Upgrade-v2-x86_64.apk)：SHA-256 `de26ffafe6b5b390632da0e2335d5d39e8d07b80471ec1479df12fa98dc27fb4`。与 ARM64 同 DEX `dfb28024e99d91000e4962aec636aa77bd4598b623d1731ede72fb31b45fe5cc`，实际包含 #07 私密恢复类与当前配对读取调整。

## 验证与限制

- [本地工件清单](../../../build/pocket-connected-upgrade-candidate-v2/manifest.json)包含两版 APK 内容 SHA-256、普通身份及已知冻结旧件。SDK 实测两新 APK 均为原单 v3 公开证书 SHA-256 `e7cacfc31401e113acd10fd9af983ac5ffbfd8f4b0d95378229185d97f3646e2`、versionCode 2；冻结两旧包完整摘要再次匹配。生产验包和 #05 门禁都通过，包括 16 KiB 对齐、ABI/JNI、签名、权限、固定离线模型 SHA 与许可。
- SDK 展开后的 AndroidManifest.xml 除 versionCode 无变化。APK 非签名成员清单相同；只有 DEX、Manifest 和三个相应 ABI 原生库重编后的二进制有变化（口型、JNI 桥、Pocket 库），未声称原生库字节不变。两件均没有新权限、外置文件或凭据，默认和个人资料不变。
- 最终隔离构建及验包退出 0，约 109.40 秒。前两次停在签名前：一次校正 SDK 版本码显示格式，另一次将顶层 Kotlin 函数文件的 DEX 检查改用准确的 `PocketPairingKt` 名称。两个 ABI 只在最终通过签名前核验后用原签名各签一次；所有临时无签材料与临时目录已清理。
- 未起用 ADB、模拟器或手机，未覆盖、迁移或读取实装资料，不宣称通过实际覆盖或其他机型。没有付费服务、上传、分发、默认切换或提交。

- 346 份文档、66 项决策及暂存区／工作区 Git 差异检查均通过。

## 断点与下一步

- 已交付精确 x86_64 路径及摘要给专用 AVD 覆盖代理。只有隔离旧 v1 → 候选 v2 验明 UID、加密库、改期草稿和配对标记保持，才可把该测试链计入覆盖证据，仍不代表 ARM64 实机或日常推广。从本轮收口无需用户操作。
