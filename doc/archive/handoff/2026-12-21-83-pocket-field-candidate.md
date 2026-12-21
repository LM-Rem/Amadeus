# 2026-12-21 · Pocket 独立验收包重建与配对提示

状态：已完成

## 任务与基线

- Dot 原生子代理，feat/plan-history@1832260；开工暂存 0、已有未暂存 51、未跟踪 117。承接 [#82 配对提示](2026-12-21-82-pocket-pairing-guidance.md)、[#48 独立恢复包](2026-12-21-48-pocket-private-candidate.md)及其 [#57 同包恢复验收](2026-12-21-57-pocket-unified-gate.md)；保留其他改动。
- #48 的临时测试证书私钥按原构建流程已清理，不能复造同一签名，也不作为普通 Pocket 原位升级。新候选使用独立包名和一次性测试证书，不用用户签名。这次不接用户手机、资料或网络。

## 改动与决定

- [构建脚本](../../../research/clients/pocket_field_candidate.py)复核 #82 两源文件、两份历史补丁、本机 SDK 及普通和 #48 各 ABI 的摘要。把 #28 改期回执与 #42 私密恢复仅叠到临时源码，在相同编译中带入 #82。原包、源码临时补丁外的文件、当前默认均不变。
- 产物在 `build/pocket-field-83/`：`Amadeus-Pocket-Field83-ARM64.apk`（526,582,478 B；SHA-256 `9a80ad686782cff9337e3ccb7480d68fbe88e064e09cabf0040d798f67d7752e`）和 `Amadeus-Pocket-Field83-x86_64.apk`（525,615,810 B；`c0c3b6121a1d256915bf96dbe39940bac242c09f18c712c5986886da76f62ece`）。`org.amadeus.pocket.field83`／versionCode 3／0.3-field-acceptance，两包同 v2 单测试证书 `e0a74b89782b97200e472ed2172b97655549ecef489c332aca20658e066095bc`，不同于 #48 与普通版。minSdk 30、targetSdk 36、唯一 INTERNET，不导出 Link、不共享 UID。可并装，不能覆盖升级，不迁入旧包数据；只交付 APK 和公开摘要，测试私钥无留存。
- [独立配对实窗脚本](../../../research/clients/pocket_field_pairing_smoke.py)只对新专用模拟器运行、不用默认 ADB。在无外网状态依次观察未接 USB 时、电脑明确拒绝模拟码时、本人主动填新码后成功联机；只允许回环合成服务及测试所需读视图等操作。不做改期、调用模型或语音。新 [Android 使用说明](../../Android客户端设计.md#pocket-83-独立现场验收候选)写明仅一次合成现场试验和并装边界。按仓库约定归档 #72 并修正原入口。

## 验证与限制

- `.venv/Scripts/python.exe -B -X utf8 -m research.clients.pocket_field_candidate` 退出 0：4 Java、9 Kotlin，双 ABI DEX 一致且含三个改动；模型、两份许可和各自四个原生库与 #48 逐成员 SHA 相同；两包 v2 验签、16 KiB 对齐、ABI 正确，普通和 #48 四 APK 构建前后完整 SHA 不变。日志 `build/pocket-field83-build.log`。ARM64 只验包。
- 新 x86_64 APK 首轮已真实启动并显示正确的未接 USB 文案，但之后测试夹具沿用旧日程查询返回形状，未测拒绝或成功，不计完整通过。修正为当前 `(plans, hidden)` 后，单独用合成后端确认只一条样例、错码被拒与正确码返回正常；第二轮专用模拟器在安装前初始化失败并回收。另一次夹具因返回键误关配对框，移除该键后，最终在 API37 x86_64 同一 APK 安装中完整退出 0：无 USB 显示传输提示；恢复 USB 不自动拨号；明确错码显示 Pocket 专用码指引且不自行重试；手动输入正确码才显示唯一合成日程；明确断开即清屏并无追加业务请求。实窗证据 `build/pocket-field83-pairing-ime.log`，APK 实测后 SHA 原样。
- 291 份文档、66 项决策及 Git 差异检查通过。此次只增加候选/研究脚本与说明；未改 #82 之后产品源，沿用其在同源状态已完成的整仓 668 项（667 过、1 跳过），不当作新包业务的现场测试。现有最低运行环境仍是 API37 x86_64；不以 minSdk30 或以前 P30 独立试点证明此版实机。#48 的私密、漏回执或双端语音运行结果不转计此新包。

## 断点与下一步

- 模拟器、独立 ADB／回环桥、临时账本及测试签名阶段已清理。现场才会需要用户参与，现在未进行。未来仅在用户明确同意的 Android 11+ ARM64 设备并装，只用准备好的合成日程，一次完成未接通、拒绝、手动配对成功三步；不要卸载普通版或导入日常资料。