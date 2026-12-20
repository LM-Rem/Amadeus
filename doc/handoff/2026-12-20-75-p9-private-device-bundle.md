# 2026-12-20 · P9 原位密钥单回包进入受限私域

状态：待用户

## 任务与基线

- Dot 子代理，`feat/plan-history`、HEAD `92eef11`，无暂存；承接 [#69 隔离私域](../archive/handoff/2026-12-20-69-p9-private-trial-candidate.md)、[#70 实体同 Wi-Fi](../archive/handoff/2026-12-20-70-p9-private-selection-recovery.md)、[#74 单回包](../archive/handoff/2026-12-20-74-p9-approval-bundle.md)。额外未见同项覆盖，保留所有已有并行工作。
- Q33/Q50，向成品推进直到需外部真实资源。只用合成和无外路虚拟网络；没有授权启动现场 LAN、接用户实体手机、读取或搬用户证书、改路由/防火墙、上线或推送。

## 改动与决定

- 原位 Android Keystore 密钥＋单公开回包接原标准私域服务。回包和本地存储域严格分开，已有回环批准不会自动变私域；手动连接才可开始原 TLS、地址、服务 CA/名称、账本和角色验证。旧 Pocket/USB、旧 v2、已签 APK 保留；同签名独立产物有前向回环恢复路线。
- 下一阶段不只列步骤：复用原服务实际 preflight/导出配置，并把准备、批准、回包和用户接线做成可验收本地入口或便携素材。

## 验证与限制

- 计划先验证物理构建和私域 profile 拒错误，再用完全隔离 Android/WSL 的标准私域端点短验；若执行环境不能安全连接两层，按级别说明而非用旧同 Wi-Fi 抵新功能。不重复旧完整测。

## 断点与下一步

- 实作 RFC1918 限定的独立 APK 与固定私域回包，接着把本机部署准备/批准步骤落地。任何剩余实体手机、真实独立主机和既有私网验收需用户明确参与。

### 最终验收与等用户的关卡

- 私域 APK `build/p9-device-enrollment/Amadeus-P9-Private-Device.apk`（versionCode 5，同原 UID、签名，SHA-256 `21168e6ec95324851b468ce19b75a4a90a77de199ce04ae05f510feb6d3b0623`）；前向回环恢复 `build/p9-device-enrollment/Amadeus-P9-Private-Device-Recovery.apk`（versionCode 6，SHA-256 `30f38f1f4fa59d5a5beb6257eba349b5d4209de0ea04ab8c973942bfa1024c21`）。回环/私域回包存储与已发回执域区分，原 v2、回环候选和日常 Pocket/Windows/USB 原件不动。
- 实际 `build/p9-private-device-delivery/Amadeus-P9-Private-Device-Delivery.zip`，SHA-256 `479df5cb2f2c119be4be07ac756783a436de35d723ea8d828189e6aba408a425`，含两 APK、原 #69 私域 PYZ、离线可执行 prepare/review/approve（Windows/Linux 入口）、逐件摘要及用法。包内无证书、密钥/测试数据。Windows 实际解包运行：新工作区、错服务 CA 拒绝、明确批准一个公回包、原工件预检 PASS，准备全过程无监听。
- Android API37 真私域 APK 生成的标准公开申请已送到**实际解包的 WSL 工件**；Linux 非 root 仅在无路由的临时 namespace，准备、审核、批准并与原服务导出 profile 对照。原 PYZ 仅在 namespace 的 RFC1918 dummy 地址监听，标准 mTLS 接受合成桌面来源；启动/关闭重启、单样例撤回保留无关对象、拒旧备份、最新恢复仅供核验。没有动宿主真实路由、网卡、DNS 或防火墙。
- 实际 Android v5 拒绝非 RFC1918 变造，只从系统选择同一份真实签发回包，预览申请和两张独立 CA、端点、账本与摘要，经确认后进程重启仍未连接；实际 v6 不卸载安装并保留同 UID/密钥申请指纹，私域绑定未被回环套用。此轮**没有给 Android 到这条 namespace 的跨宿主路径**，所以实测为 Android 绑定/恢复 + 原服务隔离私域桌面 TLS/恢复两层，不把它报成 v5 已从实体机登录或电脑关机移动网。此前 #73 已实际证明原位密钥可在受限回环 JSSE 登录、#70 实际同 Wi-Fi 仅是旧独立候选。
- Windows 包工件探针 0、隔离 Android/WSL 分层探针 0，定向项 10/10、164 文档、66 决策及 Git diff 检查通过。不复跑旧现场全链。已核本轮临时文件与测试监听清理，原 LAN 不开，无自有后台。未提交、推送、部署、花费或改系统。
- 真正下一关需要用户选择/授权自己可用的独立 Linux 主机及现有受控手机私网；不用买、不发口令。随后实际设备上由用户安装候选（不卸载日常 Pocket）、导出公开申请、选择并确认唯一回包。主机独立于待关 Windows、实体手机和移动网络不能由本机模拟替代，才可验收关机后改期、撤回、恢复。不在外部环境缺失时改变默认或让用户提前操作。
