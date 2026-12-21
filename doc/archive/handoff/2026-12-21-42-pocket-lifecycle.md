# 2026-12-21 · Pocket 私密页重建保护

状态：已完成

## 任务与基线

- Dot 子代理；feat/plan-history，1832260，接 [#36](2026-12-21-36-pocket-recovery-candidate.md)，参考普通连接页和历史 [#45](2026-12-20-45-pocket-clear.md)。核项目路线、Q30/Q34、Android 生命周期；保留其余轨道改动，交接索引由统筹登记。
- 原情况：退出前台会断开同步、清空私密文本；但同一 Android 任务重建 Activity 时，privateMode 初始普通，Bundle 只有导出字段，随后直接读取和显示普通记录。#36 的离线问答/回执没有覆盖这个重建窗口。

## 改动与决定

- `build/pocket-lifecycle-next/pocket-lifecycle.patch`，SHA-256 `489a2ced36f9fc26f6760caaff625294c9969bf869f624272e78ed45bdcd585f`。只准备 PocketActivity.kt 和新增 PocketPrivateRestore.kt，不改原源码或 APK。
- 同一任务的系统状态只保存普通/私密一个布尔值，先恢复再安装界面、载入聊天。私密恢复不调用普通日志读取，不恢复普通导出定位，初次可见状态即标明私密（也覆盖模型准备、推理和启动失败）；常规「返回普通」仍是明确的按钮动作。
- 原 Pause 继续停桥接、取消推理、清空私密文本和输入。没有保存旧私密内容、连接码、草稿内容、投影、回执或配对状态。不加权限、后台服务、通知或新依赖。完全新启动无 Android 状态时沿用普通默认，不引入跨新任务的持久私密设置。

## 验证与限制

- 执行 `python -B -X utf8 build/pocket-lifecycle-next/verify.py --studio "<本机 Android Studio 目录>"`。git apply --check 确认 #28 和 #42 可同时应用；实际完整连接版 4 Java + 8 Kotlin 离线编译通过。探针直接检查 Activity 的模式恢复→窗口/读档顺序、私密导出门槛与后台清屏停止的接线；不是 Android 实机证据。
- 宿主合成 78 个断言通过（其中 64 个恢复组合，另 14 个独立断言）。直接调用生产 Kotlin 决策，覆盖无状态默认、普通明确切换、私密不触普通读取、老/复用 Bundle、启动/生成时的私密提示；运行日志 `build/pocket-lifecycle-next/verification.log`。最初一个探针把显式按钮的私密切换误认作启动初始化，收窄到初始化段后全量专项通过。
- `tools/check_docs.py` 实过 249 份文档、66 个决策；git diff --check 和暂存检查通过。未启动模拟器、未造 APK、未执行模型或网络。没有真实 Android 旋转/系统进程重建证据，也没有触实体设备、真实资料、蓝牙或锁屏。全仓回归由统筹合并执行，不重复计数。

## 断点与下一步

- 无在途测试服务或临时编译目录。只留补丁、合成测试和 `build/pocket-lifecycle-next/验收说明.md`。不需用户现在操作。
- 在后续独立完整 Pocket 包同时并入 #28 和 #42，先用专用 Android 验证 Activity 重建、普通/私密切换和原普通导出复原，再决定是否进入日常候选。冻结 #36、旧普通 APK 和配置不动。
