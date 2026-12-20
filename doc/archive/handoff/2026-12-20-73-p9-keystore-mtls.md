# 2026-12-20 · P9 手机原位密钥接入合成 mTLS

状态：已完成

## 任务与基线

- Dot 子代理，`feat/plan-history`、HEAD `92eef11`，无暂存、无同主题后续覆盖；承接 [#72 本机申请与批准](2026-12-20-72-p9-device-key-enrollment.md)、[#64 编辑服务工件](2026-12-20-64-p9-editor-bundle.md) 与 [#68 Android 具名核对](2026-12-20-68-p9-android-named-profile.md)。
- 同一独立 Android 应用 UID 的原位密钥实际登录合成试点，不交换私钥/P12/口令。日常 Windows/Pocket/USB、旧无网 APK、旧私域 v2 均保留；没有 LAN/WAN、真实证书资料或手机。

## 改动与决定

- 独立包保留 `org.amadeus.p9enroll` 和本地测试签名，以 versionCode 2 追加内部回环合成界面，旧 APK 文件不覆盖；只向标准 Android JSSE 提供同 UID 已批准链和 Keystore 私钥引用，不实现加密算法、不改系统信任。服务用原 127.0.0.1 合成编辑工件、数值地址/固定具名 SAN/选定 CA/账本/角色严格核验。
- 复用原显式查询、草拟、确认、回执与撤回；原位路线不显示 P12/身份密码或回退，未有身份不能联。退后台/断开清会话与视图。

## 验证与限制

- 计划实际 API37 独立模拟器：同 UID 更新继承已有设备键，证实未批准不能拨号，原位 mTLS 读改确认、手机撤回确认、删身份后不能联。临时 ADB reverse 仅到专用 Windows 回环服务，明确不是实际手机或独立主机。

## 断点与下一步

- 实现 JSSE 适配和内部入口，再跑一条定向合成链并收尾。保持所有已有其它修改。

### 阶段一：同签名候选构建

- APK build/p9-device-enrollment/Amadeus-P9-Device-mTLS.apk，SHA-256 6b627215c44c1e5809e16d8a2480c58a5e8be2e81adadc2732873ce2ec94fa1c。与 #72 原品同签名、同 application id，versionCode 2，新增的合成回环 Activity 不导出；唯一 INTERNET，默认入口仍是设备证书工具。
- 原地址、证书链签名、选定 CA 摘要、标准主机名、固定 DNS SAN、账本与角色均沿用原门禁。标准 JSSE 仅得到本地 KeyStore 句柄及校验后的公链，不读取 P12、不导出私钥、不设系统级信任。新候选另外生成，旧 APK 文件未覆写。
- [回环身份使用说明](../../P9-原位密钥-mTLS.md) 与定向 smoke，正在跑实际模拟器 + 原 #64 服务。测试专用端口与临时资产会在停止后核验。

### 阶段二：Android 生成时用途保障

- 首轮诊断已实际证实 v1→初版 v2 保留应用 UID/离线证书，但未登录成功；旧密钥的生成时授权只有 SHA-256。按 [Android Keystore 供 TLS 使用的官方说明](https://developer.android.com/reference/android/security/keystore/KeyGenParameterSpec.Builder) 仅通过新候选的生成入口创建有平台 TLS 用途的专用非导出键，不修改旧钥匙、没有 P12 退路，不动 TLS/主机名/服务角色检查。旧离线身份继续可见，但须手动删除并重新登记一次，不自动换钥。
- 正用新候选实际生成并批准同一应用 UID 的新键，再读/改/撤；第一版候选视为 QA、不交付。此前 10 项定向 Windows 回归均通过。

### 最终验收

- 正式回环候选 `build/p9-device-enrollment/Amadeus-P9-Device-mTLS.apk` SHA-256 `852ee66d30cd2bf11adae26b819d0fe5161dfc7b67df591f406305733e9162b5`，原包名与签名，versionCode 2；阶段一的旧测试构建已撤下，不是交付件。#72 无网原 APK 与 #70 私域 APK 两个摘要保持原值。同 UID 升级可保留旧身份数据，但原离线键不能作 TLS 授权，必须显式重新批准适用于平台 TLS 的新密钥；没有自动换钥。
- 真 API37 Android 模拟器，原 #64 实际 Windows 工件只绑 127.0.0.1，专用 ADB 临时反向映射。新候选手机生成并批准的一把 Keystore 密钥，应用进程重启后由 JSSE 给出有效 mTLS；两个浏览步骤只选配置信息/服务 CA，不需手机 P12 或身份密码。原 #64 旧只读角色得到正常 HTTP 403。
- 从 Android 读同一合成预约 D+2；暂存 D+7 时 Windows 仍读 D+2，明确确认后 Windows 实际同步读 D+7，账本恰一次 `mobile-fixture` 写入。Windows 撤回后移动端实际 ACK，并同步显示「没有可见样例」。断开清屏；删除本机身份后重选配置和服务 CA，连接仍禁用。没有声称已完成服务端设备证书实时吊销。
- 全部真 UI/协议行为断言通过；runner 最后因测试的只读 SQLite Python 连接未显式关闭，在 Windows 临时锁库并以 1 退出。已改为标准显式关闭，核确切临时目录删除、ADB 反向映射与进程关闭。此前失败用的是旧 SHA-256 离线键，具名/资料门禁没有放宽；未重复跑已通过的产品动作。相关单元 10/10、文档及 Git 检查通过。
- 实际真机、LAN/WAN、实体电脑关机和生产身份没有在本轮验收。日常 Pocket/USB/Windows、旧私域 v2 登录未改；不再启动任何服务，旧现场监听仍关闭，无本轮后台。下一步是单独规划真实试点证书签发/撤销及 endpoint 配置移交，不把回环当云上线。
