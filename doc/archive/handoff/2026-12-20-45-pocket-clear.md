# 2026-12-20 · Pocket 离线撤销核对

状态：已完成

## 任务与基线

Codex，feat/plan-history，c14e867，接续 #44 与 #31–38。保留接手时 29 个未暂存文件与 8 个未跟踪文件，暂存为空。按需求和首验故事核对双端撤销。

## 改动与决定

Windows Session 新增 pocket_cache，按安装和模式登记摘要、状态、报告时间。日程删除事务将已知安装归为待核对。版本与恢复显示分组，Android 先登记，界面刷新后下一轮重读文件，再按同版报告。防旧编辑框复活草稿。沿用归档回放和明确授权。

## 验证与限制

真实 socket 的 test_phone_memory 通过，覆盖过期版本、跨安装、私密、重开与增量验证。连接版 x86_64 构建及签名、权限、资源检查通过。

python -m unittest discover -s tests -v 沙箱外 390/390（43.416 秒，build/test-45.log）。python tools/check_docs.py 通过 110 文档、66 决策、156 外链仅计数。git diff --check 与 git diff --cached --check 均通过。改动含 amadeus 的 phone_memory、cognition、core、archive、recovery、management、center、desktop，PocketSync 和 AgendaDraft，两项测试、两项界面探针、README、协议、数据库、Android、手册、验收、ADR 0019 及交接。无提交、推送或子代理。

python tools/build_android_preview.py --pocket-connected 分别构建 x86_64 与 ARM64，签名、16 KiB 对齐、启动、资源与权限静态检查通过。只读 LinkClean 上 .venv/Scripts/python.exe -X utf8 -u -m research.clients.pocket_connected_smoke --port 5225 --serial emulator-5610 --unified --lose-receipt 首轮误点输入法，增加软键盘收起判断后通过。真实 Windows Session、回环、DPAPI、Android 本地模型及 F1，验证离线私密、强停重启、未自动提交、漏回执重配对不重复、两句日期与交接、仍有草稿 1 → 待核对 1 → 上次报告为空 1、私密清屏。模拟器没有覆盖真机 USB、声学听感或故障文件。未连接生产云。

python tools/build_windows_preview.py --version 0.1.0-preview.10 和追加 --manager 产出本地未签名 ZIP 及 PYZ，verify 和独立 build/acceptance-45 下 install、activate、launch smoke 通过。安装目录执行 research/clients/center_smoke.py 通过，验证实际 Tk 刷新状态、索引、备份、删除与空库恢复。未切换日常版本。

## 断点与下一步

已结束本轮模拟器与专用 ADB。下一步从首验故事核对「离线手机普通原文」撤销边界，先查 pocket_import.erase 与 Android 本地历史清空后的重传逻辑。现有回报只覆盖改期草稿，尚无全端物理删除或真机验证。重装生成新编号，旧安装可能永久待核对。不要用旧版回放含新表的归档增量。
