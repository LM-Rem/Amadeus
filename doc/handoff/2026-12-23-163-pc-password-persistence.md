# 2026-12-23 · 独立电脑口令持久化 #163

状态：已完成

## 任务与基线

- Dot，feat/plan-history，HEAD 9e25e5d，接续 [#162/r2](2026-12-23-162-shared-product-candidate.md)。原有未提交、未跟踪修改保留。
- 用户要求像 PC Bridge 一样持久化独立电脑口令。仅调整本机日用启动器，复用 Windows 当前用户 DPAPI，不读取现有真实口令，不改 ECS、代码冻结槽、数据或配对凭据。

## 改动与决定

- `tools/pc_sync_entry156.py` 使用冻结版已有 `web_pc_bridge` Windows DPAPI 帮助函数；不同用途前缀、独立本机加密文件，原子替换，仅实际服务打开成功后保存，默认后续免输入。16–256 位可打印且非空白原样保留。不复用 Bridge token；`--reconfigure`、`--no-saved`、`--clear-saved` 与 Bridge 习惯一致。损坏或错误用途拒绝读取，不静默覆盖。

## 验证与限制

- Windows `python -B -X utf8 -m unittest discover -s tests -p test_pc_password163.py -v` 4/4；真实 DPAPI 加密、跨进程解密、无需提示、改密、单次忽略、清除、损坏/用途、启动失败不存及成功后保存；合成口令和隔离临时目录。实际 `Amadeus-PC-Synced.cmd --check` #162 固定槽与专用身份通过；文档检查 567/66、git diff --check 通过（仅 CRLF 提示）。本轮为启动器局部改动，整仓未重跑（#162 上一轮 1385 项已通过）。

## 断点与下一步

- 当前运行的日用服务不重启，不读取用户真实口令。下次用户关闭并重新运行同一 cmd，输入一次原口令自动保存。冻结槽与 ECS 保持不变。
