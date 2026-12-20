# 2026-12-20 · Pocket 离线改期原因

状态：已完成

## 任务与基线

- Codex，feat/plan-history，92eef11，接 #61。无暂存，保留 34 项修改和 50 项未跟踪。
- Q33、42、45、50，目标为手机可选填原因、明确确认、跨端追问与可撤回。

## 改动与决定

- 复用加密草稿和来源原文，不另建原因索引。无原因沿用旧格式。

## 验证与限制

- 已核对基线。只用合成数据。

## 断点与下一步

- 本轮已收尾，无运行中任务。下一步可从 PocketSync.kt 的 changed 分支推进冲突核对，展示新旧修订与日期，保留本机未提交原因，重新选择后仍需用户确认，不能把旧请求直接套在新修订上。

### 阶段一

- 加密文件沿用旧密钥、字段缺省兼容，增加可选原因及提交预览。PC 限定能从历史原样读回的短原因，操作重试比较完整原文。Windows 候选升至 .98，旧 APK 留于 build/story62-before。

### 阶段二

- Windows .98 ZIP 和管理器完成，.93 升级回退通过，两 ABI Pocket 连接包同签名、资源与对齐通过。test_mobile_agenda.py 9/9，覆盖中日文和边界、旧载荷、重启后换原因冲突、暂停和撤回恢复。首验模拟器仅限专用 5231/5616。同步协议、手册、方案和验收。

### 阶段三

- 专用模拟器实际输入 RoomBusy，重启、重连、取消及重新确认后仅一次 pocket_plan 带原因。丢回执未重复。Android 播完 1、开始 2 后打断，旧回执拒绝，电脑仅静音续读 2、3。联机答一次和正确原因，暂停清屏、恢复通过。旧快照已建立，待验撤回和恢复。加同日双会议多次改期隔离及日文追问后，日程 10/10、桥接 1/1 通过。

### 阶段四

- .venv/Scripts/python.exe -B -X utf8 -u -m tools.first_story_gate --adb-port 5231 --serial emulator-5616 --require-simulator 退出 0。Windows .93→.98→.93 安装、迁移、回退，双 ABI 与模拟器通过。跨端 275.9 秒，旧快照同库 DPAPI 重建重开 0.1 秒，含原因的旧原文及关联问答未复活，无关对照保留。此后才更新四件候选与真机卡步骤。

### 交付复核

- python -m unittest discover -s tests -v 用时 41.020 秒，438 项中 437 通过，Linux Python 3.13+ FIFO 监管测试在 Windows 跳过。python tools/check_docs.py 通过 140 份文档和 66 项决定，git diff --check 通过。python -X utf8 -m tools.field_acceptance status 四项 matched，无真机卡创建。只读仿真和 ADB 已结束，5231/5616/5617 无监听。
- build/windows-preview 下 .98 ZIP 与管理器、build/Amadeus-Pocket-Connected.apk 及 -x86_64 包，摘要见 tools/field_acceptance.py。回退可用 .97 与 build/story62-before 的旧包和隔离档案。降级前先处理带原因草稿，旧客户端不识别新字段，旧电脑不接受带原因的载荷。测了缺省字段与重启，未实际从旧 APK 带草稿覆盖升级。
- 电脑合成 Mock 对话、手机包内离线推理、Windows F1 静音接收器。未验实体 ARM64、物理 USB、蓝牙、真实听感、电脑关机后移动网络、生产云或锁屏。未部署、发布、暂存、提交或推送，无子代理。工作区合计 39 项修改、51 项未跟踪，含接手前工作。
