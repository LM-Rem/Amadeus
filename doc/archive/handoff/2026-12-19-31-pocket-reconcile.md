# 2026-12-19 · Pocket 草稿对账

状态：已完成

## 任务与基线

Codex，feat/plan-history，747e07d。保留[30](2026-12-19-30-primary-transfer.md)及此前全部工作，18 个未暂存、12 个未跟踪，无暂存。承接[18](2026-12-19-18-offline-agenda.md)，以成品为目标补实际连接版的改期与撤销。

## 改动与决定

amadeus/mobile_agenda.py、phone_memory.py、phone.py、session.py 增加只读 pocket_check。使用来源标识和归档代次、模式、修订的联合标识区分已撤回和其它电脑。按持久化操作原文及父链接识别已接受的改期，无须另存正文。前台 Pocket 请求不清除对话开场状态。Android AgendaDraft.kt 和 PocketSync.kt 延续加密本机单份草稿；连接确认说明核对范围，查验时不发主题和日期，仅在连接代次及草稿均未变时按明确回执清理。保留未绑定旧草稿的手动流程。更新两项测试、模拟器探针和文档，未连接用户手机。

## 验证与限制

手机改期 6 项和真实回环测试 1 项通过。python tools/build_android_preview.py --pocket-connected --sdk "D:\Code\AndroidSDK" --studio "D:\Code\Android Studio" 分别使用默认 ARM64 及 --abi x86_64，两包均通过 v3、16 KiB 对齐、启动项、权限和资产检查。出现既有 Kotlin 空判断和 JDK 工具警告。build/Amadeus-Pocket-Connected.apk 属于忽略的本机构建产物，升级时覆盖同签名安装，不卸载。

python -m research.clients.pocket_connected_smoke --port 5197 --serial emulator-5588 及追加 --lose-receipt 两轮均通过。只读 LinkClean 模拟器、真实 x86_64 连接包、Windows Session 与同机备份，验证离线改期、强停重启、显式提交、再建草稿、离线删除后重连清理、私密清屏。第二轮注入成功回执不可见，重新授权核对后手机自动清理且电脑只保留两版。沙箱外 python -m unittest discover -s tests -v 通过 337 项（80.199 秒）。python tools/check_docs.py 通过 85 份文档、66 项决策，两种 git diff --check 通过，两个 Kotlin 文件有换行提示。

未验证实体 ARM64、无线丢包、完全失联远程擦除、真实用户资料或云端。换备份代次后若旧来源也已消失，不能证明已删除，保留手工处理。停用同步即可停止查询。未改普通离线 APK。无新增依赖、暂存、提交、推送或部署。

## 断点与下一步

本次模拟器及独立 ADB 已关闭，探针退出时已移除回环映射。保留本机构建包和忽略目录内的模拟器日志。新增未跟踪交接记录一份，其余为原文件修改。下一步建议转向首验的实际语音跨端接续，从 amadeus/phone.py 的 Outputs、clients/android/link 的 LeaseWatch 与现有桌面续读游标开始，验证手动接管、失联自停、打断后不会重复已确认的语句块。不要把单端续读当作跨端通过。
