# 2026-12-20 · Pocket 改期回执真实传输专项

状态：已完成

## 任务与基线

- Dot 子代理；feat/plan-history、1832260；按维护约定保留已存在的归档、统筹及并行交接改动。接 [#28](2026-12-20-28-pocket-recovery.md) 和 [#30](2026-12-20-30-pocket-recovery-lab.md)，索引由母路统一登记。
- #30 Lab 只能预置本机状态；本轮用真实客户端 Socket 帧、Windows 回环 Bridge/Session 和一份合成 SQLite 日程，验证已提交但回执断开、手机进程重建、用户主动重核，不计为真机。

## 改动与决定

- `build/pocket-recovery-usb/Amadeus-Pocket-Recovery-USB-Test.apk`：独立身份 `org.amadeus.pocket.recoveryusb`、1 / 0.1-recovery-usb-test、2,425,036 字节、SHA-256 `a6f898534bedf89fe17ee614dae8b39e2547c93fc28fbef2204053cabe424ce1`。Android 11+，无本机库，无模型、语音、普通 Pocket/Link Activity；普通源码和旧 APK 不动，五件旧 APK 前后摘要一致。测试包的一次性 v2 公钥证书与普通版、P9 独立试点均不同，未复制旧密钥。验签与成员白名单证据 `build.log`、`result.json`。
- 从 #28 固定摘要补丁当场构建实际 PocketSync，只把地址字面量从日常端口换成隔离 `127.0.0.1:38243`，未改任何协议、授权、状态机、回执、解密或保存逻辑。只有 Android INTERNET 权限用于原本的 Socket API，硬编码专用端点，宿主 Bridge 动态端口仅绑定 127.0.0.1；没有启动公网/LAN、外网代理或手机真实连接。对于有联网能力的设备，不能把此包当常规应用安装或发布。

## 验证与限制

- 离线 Kotlin + Android SDK 36/D8/zipalign/apksigner 实际构建和验签均通过。使用项目自己的临时 LinkClean（API 37/x86_64、专用 ADB 5235/5622、禁外网和音频、未碰默认 ADB），包名隔离且未装普通版。
- 在实际 Pocket 客户端/Windows Session 上，先选出合成安排，断开 ADB reverse 后改期并保存，Windows 保持原日且改期写入为零。重新配对、点确认，Windows 确实写入后，原 Bridge 在一个真实 Socket 请求尚未写回任何回执字节时关闭连接。强停冷启仍显示“结果未知”；恢复反向映射但未重新配对时业务发送 0 帧。通过界面重新输入独立测试码后，核对原事务、清除草稿，第二次冷启仍没有旧草稿。Windows 全程只收到一次 pocket_plan，只有 1 次实际改期和两条修订（原日/新日），无重复写入。 证据为同目录 `smoke.log`；复现入口 `python -B -X utf8 build/pocket-recovery-usb/smoke_usb.py`。
- 清理后独立查询：本轮专用 ADB/模拟器进程 0，5235/5622/5623/38243 监听 0，临时 AVD 与测试库/签名目录均 0，验收 APK 摘要不变，宿主 Bridge 和 Session 已由专项退出。保留 APK、脚本和文本证据，不保留临时库、模拟器或签名。文档检查 239 份、66 项决策通过；git diff --check / --cached --check 通过。
- 未把补丁纳入普通 Pocket APK 或现场默认，也未复测物理 ARM64、真实手机 USB、手机联网、生产云、Live2D/声音/模型。此包只能用于专用实验环境。

## 断点与下一步

- 合成真实传输专项已收口，不需用户操作。优先由统筹把 #28 两份业务源码补丁应用到独立下一版完整普通 Pocket 候选；继续保留旧 APK 和签名，先对日常 APK 做双 ABI 构建/包内容对比及同库联合回归，再考虑真机或正式替换。不能用本专项测试 APK 替代完整安装包。
