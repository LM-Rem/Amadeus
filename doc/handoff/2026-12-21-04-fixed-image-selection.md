# 2026-12-21 · P7 选图片与短文共用本机磁盘墙

状态：已完成

## 任务与基线

- Dot 原生子代理，feat/plan-history@1832260，保留并行工作。承接 [#11 固定 .118](2026-12-21-11-windows-input-preview.md)、[#96 本机裁剪](../archive/handoff/2026-12-21-96-picture-crop.md) 及 [感知设计](../多模态感知系统设计.md) Q5/Q37/Q38/Q53。#06 是固定包独立证据，无产品文件冲突。
- 只读核对 .118 外包摘要后，确认内包的两份现行源码相同：Windows「选图片」仍由独立路径判断后再打开，未共用「问文档」已经验证的固定磁盘读取。没有复现竞态或探测外部来源。

## 改动与决定

- [固定文件入口](../../amadeus/document_input.py)以调用者提供的后缀表与读取上限共用 Windows 原有已固定路径、祖先及已打开句柄检查。文档仍限 UTF-8 TXT/Markdown、4 KiB、160 行。
- [图片预览](../../amadeus/pictures.py) 在 Windows 按相同门禁读取 PNG/JPEG，拒绝网络、映射或可移动驱动器、链接／目录联接、云占位及非普通文件，错误按原「图片未发送」提示，不清除聊天草稿。仍只接受 8 MiB 内源图及原有像素／规范 PNG 限制。无需重新读取才能确认，裁剪、EXIF 方向、本地手动确认、保存、取消和私密边界不变；不改非 Windows 开发预览和任何自动采集能力。
- 已更新使用手册、感知设计、速览和验收标准。只改当前源码，不触既有默认、发布包、用户目录或设备。

## 验证与限制

- [5 条新增测试](../../tests/test_fixed_image_selection.py)：真实隐藏 Windows Tk 与本机合成 PNG／JPEG 可预览，原文件、方向及元数据规则保持；纯模拟的不合格路径、远程驱动器与云占位/链接在读图前拒绝。主窗保留合成草稿、无预览、无图片会话任务或模型请求。短读仍最多读上限加一字节。
- `python -B -X utf8 -m unittest tests.test_fixed_image_selection tests.test_document_input tests.test_document_qa tests.test_document_retry tests.test_picture_cancel tests.test_picture_crop tests.test_pictures tests.test_clipboard_image tests.test_screenshot_qa -q`：48/48，11.154 秒。原有隐藏窗口合成 `research.clients.picture_smoke --fixture` 与 `--fixture --jpeg` 各通过一次，含冻结画面、历史、手写观察与删除。
- 没有访问实际网络驱动、云文件、用户图、传感器或真实模型；没有做竞态触发或安全问题复现；不把保护的合成验收当成现场 USB 或整个 P7 验收。冻结 .118 保持，整仓由主控视本批聚合，不重复单独全量。

- 本交接的本地链接及 Git 工作区／暂存差异通过。初次全仓文档检查遇到并行新增的独立 Portrait 交接非规范文件名，未改动该记录、未把全仓文档检查记为通过。

## 断点与下一步

- 源码已完成，原入口重开生效；没有本轮发布包或用户操作。将来生成新固定试用包才需要复验这一文件门禁是否随包分发。
