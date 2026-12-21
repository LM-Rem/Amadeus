# 2026-12-21 · Pocket 完整连接版恢复候选

状态：已完成

## 任务与基线

- Dot 子代理；本机日期 2026-12-21，feat/plan-history、1832260。接 [#28](2026-12-20-28-pocket-recovery.md)、[#30](2026-12-20-30-pocket-recovery-lab.md)、[#33](2026-12-20-33-pocket-recovery-usb.md)。保留既有归档和并行改动，统筹登记索引。
- 本轮构建完整 Pocket 连接版，而非状态演练或 USB 测试壳；同时要求普通离线聊天、可信 USB、加密草稿和原入口在独立候选保留。

## 改动与决定

- `build/pocket-recovery-candidate/Amadeus-Pocket-Recovery-Connected-ARM64.apk`，526,566,094 字节，SHA-256 `a44c63fbf9c11e3d66a5d0211a86413488121ca71600419f21242104b7096227`。同目录 `Amadeus-Pocket-Recovery-Connected-x86_64.apk`，525,599,426 字节，SHA-256 `d942c0a36295d5dd8c74e94ff528ec95dc88dd36596ac108df501a5cc205eb50`。
- 完整原 Pocket / Link Java、Kotlin 同编（4 Java / 7 Kotlin，其中两份为 #28 的叠加）；除独立清单身份和显示名称外不换原界面、端点/业务、模型和默认。保留各 ABI 与旧已验包字节完全一致的原生库、本地 0.5B 模型和两份许可，无下载或外部服务。原普通两 ABI APK 前后哈希相同，现有项目业务源码及配置不改。
- 包名 `org.amadeus.pocket.recoverynext`、1 / 0.1-recovery-next、Android 11+；与普通 Pocket 分开，原 launcher 是 PocketActivity，LinkActivity 仍为应用内入口。两架构共独立 v2 测试证书 `7cce0e0cf01db33675e748f59ae43f7ce4acc34286828b830edd0e3297f87db6`，不同于日常包。没有读写普通签名密钥，新验收密钥临时生成并清除。权限仍只有 INTERNET，用于原有仅回环可信 USB，无广域服务。本包可在专用机并装作验证，不发布、不用于普通数据迁移，重建后不会是同一个签名。

## 验证与限制

- `build_candidate.py` 实际离线编译、打包、验签；两份 APK 的 16 KiB 对齐、版本、包名、清单权限、原启动页和非导出 Link、原生库 ABI/ELF 和 JNI、模型/许可/原生库逐项摘要、统一 DEX 和签名均通过。复现与证据在同目录 `build_candidate.py`、`build.log`、`result.json`。
- x86_64 联合实窗结束码为 0：新的受限 Android API 37 LinkClean（专用 ADB 5236/5624，无外网/声卡）。普通 Pocket 实际内置 0.5B 离线生成一条合成问答；确认私密隐藏普通记录、连接不可用，回普通及强停新进程仍可读普通历史。主动清除该条合成问答后，再用真实 PocketSync 连到新建 Windows 合成库；断线编辑不写电脑，Windows 写入后桥在 Socket 层关闭不发回执。冷启显示结果未知、接回映射但没有重配时发送 0 帧，手动配对核对并清除草稿，下次冷启仍为空，电脑只写一次改期且正好两条日期修订。首轮脚本把仍在输入框的问题当历史完成而过早退出，见 `smoke-first.log`；守门改为真实助手行+发送键复位，不改 APK，复验全链路通过。 证据为同目录 `smoke_candidate.py`、`smoke.log`。
- 另复核本轮专用进程 0、监听 0、临时 AVD 0、临时模型/数据库/签名工作目录 0，两件候选哈希不变。文档检查 第 36 份登记后实过 242 份、66 项决策；本轮收尾遇并行 #38 临时尚未登记，已交统筹复查；git diff --check 与 --cached --check 检查通过。没有触及实体机或默认 ADB，不使用真实录音、播放或真实资料。
- ARM64 为静态验包，实体 ARM64 推理、真实 USB 线、切换音频及独立云/移动网络不在本轮。候选也不是默认版本或发布包，不把范围外结论计为完整成品。

## 断点与下一步

- 完整候选可供下一步合成或实体场测；ARM64 如验真机，须用支持 Android 11+ 的授权设备单独并装，不卸载/覆盖普通版、不导入真实档案。冻结 .107、日常 APK 和默认入口未切换。不需要用户现在操作。整库单元测试由统筹统一计入，不按本轮重复记数。
