# 2026-12-21 · 正面胸像与眼部小样

状态：待接手

## 任务与基线

- Codex，feat/plan-history，1832260，无暂存。保留既有多处修改、删除、未跟踪的 PortraitLab 与其他工作。承接[三图基准](2026-12-21-19-portrait-standard.md)。

## 改动与决定

- 按 README 推进本地白大褂胸像和静态眼部检查，保留原图。
- 新增未跟踪的 [对照页](../../PortraitLab/bust.html)，更新子项目 README。原图只取景，眼部独立 SVG 示意，无上传、生成服务或业务协议改动。回退可移除页面并恢复对应说明。

## 验证与限制

- 正视图 804 × 1956，估计虹膜中心 (313,349)、(488,349)，刘海覆盖上睑。Edge 默认截图复查已修正单眼裁切和参考线默认可见，五行均完整。未手测切换、跨图校准或真人评价。
- python -m unittest discover -s PortraitLab -v 两项通过。根目录 python -m unittest discover -s tests -v 共 750 项，沙箱内 14 个权限错误、2 个联接失败、2 跳过。沙箱外以 -k 复测 test_p9_、test_pocket_connected_upgrade、test_windows_、test_document_input 共 154 项，1 跳过，其余通过。日志 build/portrait-bust-tests.log、build/portrait-bust-retest.log。python tools/check_docs.py 通过。

## 断点与下一步

- 打开对照页，按 README 对齐另两张参考，再细化眼睑与刘海遮挡并验证同脸合成。未绑定或制作视频。截图与浏览器测试目录在 PortraitLab/output/，无运行中任务，未提交。
