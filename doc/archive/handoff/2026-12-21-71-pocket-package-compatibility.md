# 2026-12-21 · Pocket 冻结候选与普通版安装隔离

状态：已完成

## 任务与基线

- Dot 子代理，feat/plan-history@1832260；开工暂存 0、已有未暂存 42、未跟踪 82。承接 [#48](2026-12-21-48-pocket-private-candidate.md)、[#57](2026-12-21-57-pocket-unified-gate.md)、[#60](2026-12-21-60-pocket-source-story.md)、[#61](2026-12-21-61-pocket-voice-owner.md)；保留其他改动。
- 本轮只判定冻结候选能否原位更新普通连接版，以及实际并装是否保留普通历史、候选是否默认空白。只用已有原件、临时模拟器与合成资料；不修改默认 APK、真实手机、签名和服务。

## 改动与决定

- [包身份与并装验收](../../../research/clients/pocket_package_compat.py) 固定四个 APK 的原始摘要，验证签名、身份、DEX、ABI、对齐及最低 API。为 [已有验收](../../../research/clients/pocket_unified_gate.py) 的屏幕控件读取增加可选包过滤参数，原调用默认不变；更新 [Android 指南](../../Android客户端设计.md#独立恢复验收候选不是日常版升级包)。
- 普通连接版 `org.amadeus.pocket`，versionCode 1、单 v3 本地签名证书 `e7cacfc31401e113acd10fd9af983ac5ffbfd8f4b0d95378229185d97f3646e2`，ARM64 为 `1a56c4d8c384e8da870491f69622f9af540db89a97f2c266998a5320dbe9c03a`，x86_64 为 `a84890ab5d8b6161c6cf7a3c60b3e7c99684a7039490e5c6dc81f9c177b8ca7b`。恢复候选 `org.amadeus.pocket.privatenext`，versionCode 2、单 v2 独立签名证书 `93b078c019711991ee0e93882dd76a34c7bcb60306c2ffec8eef34f0a3cec7aa`，SHA 与 #48 一致。两套包均为 minSdk 30／targetSdk 36，仅 INTERNET，不使用共享 UID；各自两 ABI 同 DEX、每 ABI 只含其对应的四件库。不同包名和签名，所以不是原位升级，不需要卸载普通版。
- 只留下真正原位升级的设计：未来将功能合到原身份源码，保留原签名，构建号高于实装版；先用临时旧安装检查覆盖前后 UID、加密历史、草稿和配对编号，再谈交付。缺少原签名则停在独立试用，不仿冒升级、不清数据、不改系统信任、不默认导出明文。这次没有制作这种升级。

## 验证与限制

- SDK 实测四冻结包通过签名、manifest、16 KiB 对齐和文件校验。首试验收误把普通版也要求 v2，未进入模拟器；用实际 SDK 输出纠正为普通版 v3、候选 v2，两者均通过可信 SDK 验签。
- `.venv/Scripts/python.exe -B -X utf8 -u -m research.clients.pocket_package_compat --coinstall` 退出 0（证据 `build/pocket-private-candidate/package-compat71-coinstall.log`）。在新专用 API37/x86_64 中，普通版先完成一条实际端侧 Qwen 合成对话，冷启读回。安装候选后两包同时存在、UID 独立且普通 UID 不变，候选首屏不显示普通合成对话。候选也完成独立合成一轮；两包轮流冷启，只见各自对话。无 guest 默认路由、ADB reverse、导入或电脑桥。清理后重新核实四个 APK 字节摘要均未变。
- 3 项草稿／读屏定向回归通过；277 份文档、66 项决策、语法及 Git 差异检查通过。整仓以本批统筹结果为准。未测试 ARM64 运行、实体手机、真实数据/USB/云端、跨 App 草稿或密钥迁移、覆盖升级、锁屏或后台声学。
- [P30 Pro 的既有现场结论](2026-12-20-79-p9-p30-replacement-field.md)仅适用于 P9 Android10-r2 独立 App（API 29），不证明 Pocket（API 30）可在该机运行；不从鸿蒙版本号推断底层 API。

## 断点与下一步

- 专用模拟器及临时合成数据清理完毕，四旧包、默认 APK 与日常资料未变。需要测试恢复候选时可在明确授权、Android 11+ 的 ARM64 设备上并装，只核验合成样例；如继续做正式覆盖，先造可回退的临时旧安装并重用它的测试签名演练。同用户实际升级与数据迁移保持未验收，当前无需用户操作。