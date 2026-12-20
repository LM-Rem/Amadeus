# 2026-12-20 · P9 手机原位密钥配对前置

状态：已完成

## 任务与基线

- Dot 子代理，`feat/plan-history`、HEAD `92eef11`，无暂存。承接 [#38设备审批](2026-12-20-38-p9-device-pairing.md)、[#69私域试点](2026-12-20-69-p9-private-trial-candidate.md) 和 [#71Pocket入口](2026-12-20-71-pocket-private-pilot-entry.md)，保留其它并行。
- Q33/Q50：不把手机私钥做成 P12 搬运。只用合成且离线的独立认证前置；旧试点、普通 Pocket/USB、现场证书和真资料都不碰。

## 改动与决定

- 未发现已审可打包的 PKCS#10 库，不自制 CSR、DER 或协议。Android 平台生成不导出的试点 EC 密钥，导出平台自签标准 X.509 公共申请；Windows 使用 OpenSSL 专用短期合成 CA 经人工比对并签发 clientAuth；手机确认 CA 公开指纹后导入证书链、核对原 Keystore 密钥。用 Android/标准 API，不出私钥，不发 P12 或密码，不自动批准。
- 收敛为无网络权限独立 Android 工件与离线工具。若没有同一轮接到真实 mTLS，不宣称原 v2 无密码或生产配对。

## 验证与限制

- Windows 已装 OpenSSL，Android 已装 SDK/JBR。计划定向真模拟器跑实际文件选择器、确认、重启、注销；不启 LAN/WAN、不用实体手机。

## 断点与下一步

- 实现独立 Android 入口与 Windows 审批工具，跑真实合成材料往返并写实测限制。

### 阶段一：独立离线工件就绪

- Android `org.amadeus.p9enroll`，独立测试签名；最终 APK `build/p9-device-enrollment/Amadeus-P9-Device-Enrollment.apk`，SHA-256 `053791b8c861e2348b9747e7daeaf118f6ec35991f0104bc2b6c38913c619bd5`。对齐、验签、零 Android 权限（无 INTERNET）、禁止备份和明文；不替换 #70、#71。
- Windows `tools/p9_device_certificate.py` 独立合成 CA 与 OpenSSL。拒非固定合成公申请、错误指纹、覆写；只在人工核对后签发 clientAuth 公链。同设备 Android 明确核对 CA 指纹，检查证书期限/用途/公钥，并使用原 Keystore 密钥签名自检；保留公链而非私钥文件。
- [独立操作文档](../../P9-设备证书前置.md)说明只交接两个公开文件、没有身份密码，原 v2 的实际登录仍未替换。正在跑真实隔离 API37 证书文件往返及注销。

### 最终验收

- 独立 Android API37/x86_64 模拟器、无默认路由、无反向映射；真实 APK 生成 Keystore 试点密钥（平台对象不提供私钥编码或格式），借 DocumentsUI 导出一张标准公共证书。Windows OpenSSL 从实际导出文件比对同一 SHA-256 申请指纹，拒绝错误指纹，显式正确核对后只产生 24 小时 clientAuth 设备证书和公开 CA，拒绝覆写。两次公开文件传递，无 P12 或身份密码。
- 同一真 APK 经系统文件选择器导入，显示 Windows 相同 CA 指纹；取消不入库，明确确认后匹配原公钥、证书期限/用途/签名，并用原 Keystore 私钥完成标准本地签名验证。进程强停后能读回同一已批准身份。显式删除后再生成密钥，旧链被拒，没有回退到原身份。
- 定向 `research/clients/p9_device_enrollment_smoke.py` 行为及清退退出码 0。相关 Windows 单测 4/4、158 文档、66 决策及 Git 差异检查通过。未重跑旧实体 Wi-Fi 或全量测试。Android APK 验签与零权限验证通过，不验证硬件级保护。
- 没有联到任何服务或用此次证书完成 mTLS。旧 #70/#71 和默认入口不动，未用现场密钥、真资料、实体手机、WAN或系统权限。模拟器、ADB 与试点均无监听，合成临时工作区已清除。
- 下一独立验收：仅针对后续批准的合成回环服务，将已核验的 Android Keystore 私钥句柄及已批准链交给标准平台客户端证书接口，与主权固定服务实际完成 mTLS、设备撤销和证书过期；不使用 P12 回退。只有这条通路完成才替换实际合成客户端的身份文件/口令。真正跨机仍需独立主机和经过授权的手机私网。
