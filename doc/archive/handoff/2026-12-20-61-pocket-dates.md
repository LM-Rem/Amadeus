# 2026-12-20 · Pocket 日程与改期历史

状态：已完成

## 任务与基线

- Codex，feat/plan-history，92eef11，承接 #60。无暂存，保留 #51–60 已修改及未跟踪的客户端、问答、试点、研究、文档和测试。
- Q33、45、50，推进日常 Pocket 与 Windows 日程核对及撤回。

## 改动与决定

- 核查已有联机与同步入口，保持明确授权和私密边界。

## 验证与限制

- 已核对基线与首验故事，使用隔离合成数据。

## 断点与下一步

- 本轮收尾。下一步从 AgendaDraft.kt、PocketSync.kt 与 mobile_agenda.py 核对离线改期能否自愿附原因。目前只录日期，首验原因由电脑补录。增加原因需兼容存量加密草稿、原操作重试、来源绑定、隐私、撤回与旧备份。

### 阶段一

- 日常 Link 经 chat.send 已可复用 Windows 问答，补三选一预览。发现 Link.publish 直接共享最近 12 轮，暂停召回虽会从日程移除却未过滤关联文字与语音，拟补同源过滤及实测。重编前保留原两套 APK 在忽略目录。

### 阶段二

- x86_64、ARM64 Pocket 连接版已离线重编，签名、权限、16 KiB 对齐与资源检查通过；旧包留于 build/story61-before。Windows Link 限定最近 12 个槽位后再过滤暂停主题，不用旧对话补齐、不转播上轮。test_phone.py 13/13 通过。扩展首验夹具与源码一致性检查，准备 .97 和真实模拟器验收。

### 阶段三

- Windows 安装和 APK 对齐已过。专用 LinkClean 已见断网改期、漏回执恢复，实际 Android AudioTrack 中断第二句，旧回执拒绝，Windows F1 静音接收器只续第 2/3 句。随后追加同日原因，手机真实预览和确认次数与原因，暂停清屏、恢复均过，等待同库撤回恢复结果。桥接定向新增合成中暂停与历史不补位后 14/14。

### 阶段四

- .venv/Scripts/python.exe -B -X utf8 -u -m tools.first_story_gate --adb-port 5231 --serial emulator-5616 --require-simulator 退出 0。Windows .93→.97→.93 安装、迁移、回退通过。双 ABI 同签名与应用代码，Windows 参与模块与安装包一致。全链仿真 291.3 秒、同库 DPAPI 恢复 0.1 秒，撤回的问答及原因未回流，对照仍在。没有真实 USB 连接。
- 在上述实测通过后才更新 tools/field_acceptance.py 四件本地候选摘要及手机问答步骤，旧卡保留不沿用。新版工具不产生任何已验真人结论。

### 交付复核

- 独立 Link 同步重编两架构，签名、资源、权限与对齐通过。python -B -X utf8 -u -m research.clients.android_link --dates --port 5231 --serial emulator-5616 真实 x86_64 安装，确认取消不发、单选不发、确认一次只答次数、撤回后清空内容与朗读。独立模拟器及 ADB 已退出，5231/5616/5617 无监听。旧包备份 build/story61-before，APK 未上传。
- python -m unittest discover -s tests -v 主机全量 435 项，434 通过、1 项 Linux FIFO 跳过，48.485 秒。python tools/check_docs.py 139 文档、66 项决定通过；git diff --check 通过。python -X utf8 -m tools.field_acceptance status 四项 matched，未创建真机卡。同步 [首验](../../First-story-local-gate.md)、[协议](../../API与通信协议.md)、手册、方案、Android 和验收。候选四件的完整 SHA-256 见 tools/field_acceptance.py。
- Windows 交付 build/windows-preview 的 .97 ZIP 和同版管理器。Pocket 连接版 build/Amadeus-Pocket-Connected.apk（ARM64）及带 -x86_64 后缀的模拟器包。电脑使用合成 Mock 对话，Android 离线使用包内模型，F1 为静音交接。无真人听感、实体手机、物理 USB、蓝牙、PC 关机移动网、生产云或通知结论。回退可用旧包与旧版隔离档案，旧验收卡不继承。未暂存提交、发布或推送，无子代理或运行中任务。
