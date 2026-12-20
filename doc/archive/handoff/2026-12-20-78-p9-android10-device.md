# 2026-12-20 · P9 Android 10 备用机兼容候选

状态：已完成

## 任务与基线

- Dot 子代理，`feat/plan-history`，HEAD `92eef11`。用户的备用华为 P30 Pro 安装 [#75](../../handoff/2026-12-20-75-p9-private-device-bundle.md) 私域 v5 报「解析包时出现问题」。之前 [#76](2026-12-20-76-p9-private-device-wifi.md) 的实体机通过，保留 [#77](2026-12-20-77-p9-device-revocation.md) 工件。

## 改动与决定

- 原 v5 实物 86,220 字节，完整校验和发行 ZIP 相同；Android 11（API30）为最低，目标 36，无本机库或 ABI 限制。标准 APK v3 验签通过。
- 新候选先审 SDK 库调用，兼容旧系统不允许更改 TLS/Keystore/服务访问边界或既有 APK。仅当前 Android 平台受支持时使用。

## 验证与限制

- aapt2、apksigner 与 Android SDK API 表已核。原 v5 有三个形态的 API30 集合工厂和一个 View API30 调用，只改 minSdk 会失败。本机 SDK/镜像为 API37，暂没有 API29 运行环境。

- Android 10 独立候选构建完成：`build/p9-device-enrollment/Amadeus-P9-Private-Device-Android10.apk`，86,220 字节，SHA-256 `1bac7808cf39e1eb5c3cc98852fc2b06bf6a361b1cba8e5204dbfdcbf286c400`。包名 `org.amadeus.p9enroll.qcompat`，v1，minSdk 29、targetSdk 36、唯一 INTERNET 权限，无 ABI 绑定。v2/v3 按对应平台范围都验签成功，仍是原试点签名；原 v5 摘要未改。
- 使用旧版等效集合 API；API 30 的 View API 已正确加 30 门禁，API 29 使用官方安全窗口策略保护内容。原 Keystore、标准 TLS、精确 CA/端点/账本、手动连接及无备份策略不变。只读核完新候选 479 个 SDK 直接引用，除有 30 门禁的一处外都在 29 以内。
- P30 的设置仅显示 HarmonyOS 4.0.0，不能据此推定 Android API。继续使用这个候选验证实际安装，不绕过系统保护，也不为不明 API 等级进一步降门槛。

- 首轮 API37 实窗已通过 Keystore 申请、离线签发、单文件导入与重启；进入私域子页失败，定位是原应用名硬编码使分离的兼容包拒读同 UID 已批准状态。没有撤掉应用名检查：修正为与构建的精确包名匹配，两处入口仍拒绝其他包。
- 请替代使用同独立包名、同签名的 r2：`build/p9-device-enrollment/Amadeus-P9-Private-Device-Android10-r2.apk`，versionCode 2，86,220 字节，SHA-256 `212828b880b7ee586db08f97aa156716ad7b304e6ba5dd057ce8cbfccbfaa8b2`。更早 r1 保留但不能用于配对。r2 静态引用核查、v2/v3 验签和 6 个定向回归已通过。

## 断点与下一步

- r2 在专用 Android API37 模拟器实际安装打开，真实 Keystore 生成/导出公开申请、Windows 用 #77 工件离线签发、单文件选入并核对、强停重开后保持批准、进入私域子页看见端点且仍「未连接」；无访客默认网络路由或映射。首包 r1 的包名阻塞已实证解决。
- 6 个定向回归、169 文档/66 决策及相关 Git diff check 通过。自有 ADB/模拟器清理。未开 LAN、未操作实体手机、未改系统防火墙/原 APK。
- 轮到 P30 操作者以正常方式安装/打开 r2。没有 API29 镜像或用户设备的实测；HarmonyOS 4.0.0 不是可确认的底层 API 级别。如仍拒安装，只用原系统提示判断，不降级系统、不关闭安全开关。本轮不为不确定设备降低到 API28。
