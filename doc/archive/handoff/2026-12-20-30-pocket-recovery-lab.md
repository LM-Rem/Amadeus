# 2026-12-20 · Pocket 改期恢复独立验收包

状态：已完成

## 任务与基线

- Dot 子代理；feat/plan-history、1832260，接 [#28](2026-12-20-28-pocket-recovery.md)。保留其他轨道的源码、APK 和文档改动；本次只新增隔离 build 与第 30 份交接，索引由统筹统一登记。
- 日常版改期恢复仍由下一版整合。本轮把新状态做成可装、可观察的独立合成流程；没有真机、真实用户资料或公网授权。

## 改动与决定

- `build/pocket-recovery-lab/Amadeus-Pocket-Recovery-Lab.apk`（2,392,268 字节；SHA-256 `cf7aa129618f79a187c92870a5e09b065a41b24958aa903d85080d17c61ca6a8`）。`org.amadeus.pocket.recoverylab`，versionCode 1 / 0.1-recovery-lab；minSdk 30、targetSdk 36；没有本机库限制，使用同一 APK 测 x86_64 或 ARM64（ARM64 尚未实际执行）。
- 从固定摘要 #28 补丁抽取原菜单/编辑器，使用实际 PocketDraftRecovery 和本包独立 AgendaDraftStore（noBackupFilesDir、Android Keystore/AtomicFile）。只用三个明确载入的合成样例；不在启动时补建。不编普通 Pocket/Link、模型、语音、TLS、连接入口或套接字代码；无网络权限、无配对、仅单个启动 Activity，禁止应用备份和明文传输。
- v2 单签名，公钥证书指纹 `c60bb1f7c6dde68044cb4514d1c6829ee979b7cc84013f6313a46a0b36311d4c`，与普通连接版和 P9 单回包不同，仅本包独立临时签名；没有复用既有私钥，临时目录已闭合。不能覆盖普通包，也不会读取其资料。只建议在隔离测试机使用；验完可单独卸载，重建也不要覆盖测试包旧签名。

## 验证与限制

- 离线 JBR/Kotlin、Android SDK 36/D8/aapt2/zipalign/apksigner 实际构建。aapt2/DEX/ZIP 白名单、zipalign 16 KiB 和 apksigner v2 单签均通过。只有清单、resources.arsc 和 classes.dex 三项；无模型、资产、密钥或伴随 APK。五个既有 APK 的前后 SHA-256 一致。证据 `build/pocket-recovery-lab/result.json`、`build.log`。
- 经统筹释放独占时段，运行 `python -B -X utf8 build/pocket-recovery-lab/smoke_lab.py`，沿用项目临时 LinkClean（Android API 37 x86_64、禁网络与音频、专用 ADB 5234/5620，无默认桥、无映射）。实际 UI 验得：首次安装无草稿；未提交可进入真实编辑器且不能提交；回执未知样例强停重启后仍明确提示、不出现重发；取消删除保留，显式删除后冷启动仍为空；拒绝样例冷启后与未知回执明确不同。该证据是本包真实 Android Keystore/页面演练，不把预置状态说成真实远端回执。见 `smoke.log`。
- 独立复核：属本案的模拟器/ADB 进程 0，5234/5620/5621 监听 0，临时 AVD 目录 0，临时签名目录 0，验收后 APK 哈希不变。git diff --check 与 --cached --check 通过；并行索引登记完成后文档检查为 236 份、66 项决策通过。
- 未触实体手机/真实 Android USB 或 LAN 服务；普通应用的端到端真实网络重连、真实回执故障、移动网/独立主机均未被此包验收。静态验签结果文件中的 `deviceInstallationTested:false` 是指构建当时、也不是实体机安装；模拟器执行另附 smoke.log，勿混为一谈。

## 断点与下一步

- [#28](2026-12-20-28-pocket-recovery.md) 的下一版普通 Pocket 补丁仍未整合，冻结 .107、日常 APK 和默认入口不动。没有需用户操作的动作。
- 下批用隔离候选把 #28 应用到完整连接版，和合成 Windows 库复演 USB 连接、真实丢回执、冷启动核对以及无重复写入后，再纳入正式候选。独立合成验收包不用于日常产品或替代真人验收；使用步骤随 build 中的 `试用说明.md`。
