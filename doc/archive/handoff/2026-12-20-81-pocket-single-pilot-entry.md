# 2026-12-20 · Pocket 显式单回包试点入口

状态：已完成

## 任务与基线

- Dot 子代理，`feat/plan-history`、HEAD `92eef11`。接续 [#71](2026-12-20-71-pocket-private-pilot-entry.md) 三文件入口、[#79](2026-12-20-79-p9-p30-replacement-field.md) 实体备用机和 [#80](2026-12-20-80-p9-windows-device-manager.md) 离线管理，保留既有并行修改。

## 改动与决定

- 独立 Pocket 试点候选 x86_64/ARM64；普通 Pocket/USB、既有候选和客户端 APK 原样。显示用户明确选择的两个单回包版本，旧 v2 单列兼容，不自动回退。只打开独立正确签名、精确版本和不同 UID 的应用，不传资料或自动安装、连接。

- 两个实际候选都从现有构建入口生成：ARM64 `build/Amadeus-Pocket-P9-Single.apk`（`d89f73e99bb29ed1dd34569481e8b0017db3f14fedf2e63cd7d4c1c26f94bcf3`），x86_64 `build/Amadeus-Pocket-P9-Single-x86_64.apk`（`ff04748ae20dd728627cc004c6bc3d21478f60ea21e90ba78e357fd9be7e795e`）。签名与之前候选相同，较旧候选的 versionCode 1 正常前进到 2；普通 Pocket 不变。
- 精确包可见范围只包含前述三款。仅版本 5、2、2 与各自单一当前签名、不同 UID、已启用的固定导出 Activity 一致时才允许跳转；禁止附加数据。保留旧 P12 的三文件路径；不会自动改开未选版本。原 APK 保留。

## 验证与限制

- 从实际构建检验身份和权限、普通 Pocket 不发现目标；目前没有实体设备和局域网操作授权。用独立无网模拟器测试真实菜单和 APK。

## 断点与下一步

- 专用 API37/x86_64 真机型模拟器运行 `research/clients/pocket_single_pilot_entry_smoke.py`，实装 v1→v2 原位更新保持候选自己的 Android UID。缺少目标和同签名 v4 不会回退到旧三文件；三个正向版本均经二次确认后在各自 UID 启动，均显示未连接。取消留在 Pocket、私密不显示按钮；返回保留自身合成草稿，目标不含草稿，USB 仍断开。无访客默认路由、无端口映射，脚本退出 0。
- 现有普通 Pocket x86_64 原包静态验签、ABI/许可证和没有试点可见声明通过；相关定向测试 7 通过、173 文档/66 决策与 Git 差异检查通过。没有重跑整仓和旧 P30 Wi-Fi。ARM64 仅实物构建和签名/包体验证，未安装实体设备。
- 入口与准确包名见 [Pocket 使用说明](../../P9-Pocket试点前置.md)。没有本轮服务、模拟器或 ADB 后台。普通 App 和日常档案未改。如果希望验实体 Pocket，需要用户亲手安装这个独立候选；不为此开启 LAN。独立主机、电脑关机和移动网络仍是另一条未验收事实。
