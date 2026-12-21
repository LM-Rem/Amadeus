# 2026-12-21 · 普通 Pocket 连接版升级发布门禁

状态：已完成

## 任务与基线

- Dot 原生子代理；feat/plan-history@1832260，保留其他工作。承接 [#07 普通 Pocket 私密恢复](2026-12-21-07-pocket-private-source.md) 与 [#71 普通与候选公开身份](../archive/handoff/2026-12-21-71-pocket-package-compatibility.md)；当前索引由主控统一登记。
- 普通 Connected 原双 ABI 都是 `org.amadeus.pocket`、`versionCode=1`，现版普通构建固定为 1 并使用旧输出。独立 P9 的门禁只针对另一包名，不能用于此原位升级。此轮只补最窄普通 Connected 交付准备，保留独立 APK、普通离线和所有旧构建行为。

## 改动与决定

- [既有构建入口](../../tools/build_android_preview.py)增加显式 `--pocket-connected --connected-update-version-code N`。N 必须严格高于基准；新的每 ABI 独立隔离目录只输出 `*.apk.unsigned`，显式不可安装，不走任何签名分支。相同版本/ABI 的既有输出不覆盖；同时到达也以只创建方式避免覆盖。其他构建和输出不变。
- [只读身份门禁](../../tools/pocket_connected_upgrade.py)设 `baseline` 与 `check`。固定两份旧 Connected APK 的完整 SHA，使用现有 Android SDK 的 `aapt2` 与 `apksigner verify` 对两 ABI 查包名、构建号、启动 Activity、最低/目标 SDK、权限和可验证的同一单 v3 公开证书；`check` 只接收严格高于实际已安装号的成套已签 APK，拒绝读中改变。不找密钥，不输出 APK、安装或发布，不把签名有效冒充设备上的升级保留验证。
- [Android 交付说明](../Android客户端设计.md)给出分开的准备、身份核对和临时覆盖验收顺序。

## 验证与限制

- 本机 Android SDK 真实 `baseline` 退出 0：两份普通 Connected 旧包确切 SHA 均匹配，`org.amadeus.pocket`、版本 1、ARM64/x86_64、API 30/目标 36/普通 Connected 权限及单 v3 证书一致。公开证书 SHA-256 为 `e7cacfc31401e113acd10fd9af983ac5ffbfd8f4b0d95378229185d97f3646e2`；这并不能证明签名能力仍可用。
- [9 项定向测试](../../tests/test_pocket_connected_upgrade.py)通过：完全临时合成产物经真实构建路由传递高版本号，截获 SDK 动作确认不触签名、不给普通路径出包、不覆盖旧文件；拒绝不升版、错误包/ABI/权限/签名、复数证书、非 v3、输入中途改变、缺一 ABI、旧完整摘要错误和无签文件。合法候选路径只用模拟 SDK 公共输出，未假称本地持有原签名能力。
- 没有真实编译/签名候选、设备/模拟器安装、真实数据或重跑整仓；不以合成门禁结果当成真实覆盖退路。未创建新正式 APK，没有改已有普通/Field83 包、默认值、Android UI 或真实密钥。

- 另从两个真实 CLI 入口执行三次负例：普通离线误带升级选项、Connected 重用版本 1、验包指定候选等于目标版本，均退出 2 且无输出产物。342 份文档、66 项决策及暂存/工作区差异检查通过。

## 断点与下一步

- 无待清理进程或用户操作。只有确认准备可原位安装的候选时才需另获原签名使用许可或可信签名端返回两份已签 APK；不需要在聊天交出签名密钥。身份门禁过后，还需授权隔离普通安装做覆盖验证，确认 UID、加密历史、草稿和配对编号；不符即保留旧版，不卸载，不强降或换证书。
