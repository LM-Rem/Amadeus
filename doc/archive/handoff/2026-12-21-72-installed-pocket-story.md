# 2026-12-21 · .113 实装与固定 Pocket 跨端首验

状态：已完成

## 任务与基线

- Dot 原生子代理，feat/plan-history@1832260，开工无暂存；10 条既有删除、32 条修改与 88 条未跟踪照留。承接 [.113 安装候选](2026-12-21-69-windows-unified-trial.md)、[独立 Pocket 身份](2026-12-21-71-pocket-package-compatibility.md)、[源码日程与撤回](2026-12-21-60-pocket-source-story.md)、[源码语音互斥](2026-12-21-61-pocket-voice-owner.md)。
- 可验证的缺口是 .113 实装配固定 Pocket 的合成跨端路径；此前两个子场景是加载工作区源码。目标不包括升级普通 APK、实体硬件或云主。

## 改动与决定

- [已有 .113 安装回退门禁](../../../research/clients/windows_unified_trial.py)新增验收专用 `--replay --pocket-story`，不允许从构建路径走，也不动原 `--replay` 选项范围。管理器从可信本机冻结包实际装到一次性根；隔离子进程检查 APPDATA 双路径、真实版本路径及应用导入的文件来源。Python 仅能绑/连回环；仅允许明确 SDK ADB/AVD，拒绝主机音频和模型载入。沿用 [Pocket 门禁](../../../research/clients/pocket_unified_gate.py)；一次独立 AVD、一个 APK 安装，两段分别独立的 Windows 临时数据库/会话；无普通资料迁移。
- 更新 [首用验收](../../First-story-local-gate.md#当前源码与独立恢复候选) 与 [版本证据矩阵](../../真机与试点验收.md)，不改 .106 现场卡资格、程序、默认或包。#73/#74 仅当前源码改动，不写入旧 .113；两路独立交接已登记，按规范移动旧三条和修链接。

## 验证与限制

- `.venv/Scripts/python.exe -B -X utf8 -u -m research.clients.windows_unified_trial --replay --pocket-story` 退出 0（`build/windows-unified-trial/installed-pocket-story-72-final.log`）。首次仅因 Windows Popen 审计参数不同未启动 AVD；精确解析已知路径后成功，没有放宽端点/进程权限。
- .113 外包、内包和管理器摘要与 #69 完全相同，实核 98 个成员；试前/试后核对 .113 外包、.111 回退锚点、两份 #48 APK 的完整摘要，四件均未改变。APK 双 ABI 经 SDK 验签、DEX/ABI/对齐均过；只有 x86_64 实际安装运行，包名 `org.amadeus.pocket.privatenext`，非普通 APK。
- 真实 .111→.113→.111、三次 Tk 自检、支持的独立 DPAPI 配置及回退恢复通过；相互资料与普通合成哨兵未变。跨端测试进程加载的 33 个 `amadeus` 模块全来自已实际安装的 .113，而非改动中的工作区。
- 固定 Pocket 在模拟器实际完成一轮离线问答与私密恢复；随后在固定合成日期离线编辑，不写电脑。明确提交但回执丢失，只写 1 次；重新配对清草稿。原定周五无建议，周一见新来源；撤回后全新连接读空，从旧快照和 35 条增量恢复不复现，合成对照保留。
- 同一 APK 安装、另一临时 Windows 语音会话用受控 PCM 与 Android 软件 AudioTrack：PC 排空 1，Android 排空 2，PC 只补 3；迟到票无效，未观察到双方同时占用，后台、断线、私密均停播清屏，重连不自动播。非真实声学时延、实体 USB/蓝牙/锁屏，也未做独立主机或电脑关机移动网络、发行包覆盖和真实用户迁移。
- 72–74 单次整仓 `.venv/Scripts/python.exe -B -X utf8 -u -m unittest discover -s tests -v` 退出 0，650 项/72.543 秒，649 通过、1 Linux-only 平台跳过、0 失败（`build/final-common-72-74.log`）。[观点来源](2026-12-21-73-opinion-source.md)、[图片撤销](2026-12-21-74-picture-cancel.md) 的适用范围见各自交接；全仓是源码回归，不当作安装版的全部功能验收。280 份文档、66 项决策、语法与 Git 检查均通过。

## 断点与下一步

- Android/ADB/临时档案及预览安装已回收，独立监听 0，无发布或提交。安装版双端本机合成门槛完成；再向正式版本推进应另行冻结含 #73/#74 的候选。实体设备及独立主机测试保留为后续实测，当前不需要用户操作。
