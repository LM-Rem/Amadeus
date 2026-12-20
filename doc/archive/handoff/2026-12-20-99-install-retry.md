# 2026-12-20 · Windows 安装目录发布有限重试

状态：已完成

本路交付独立补丁，主控集成情况见 #94。

## 任务与基线

- DotMCP 原生子代理，feat/plan-history，起始 HEAD 9bd5379。前序 [#95](2026-12-20-95-daily-build.md) 和 [#94](2026-12-20-94-daily.md) 分别记录预览安装目录原子改名偶发 WinError 5。
- 本轮只在隔离目录制作修补；开工时没有暂存，保留所有并行未暂存/未跟踪改动。没有改动 amadeus/、build/windows-preview、.103/.104 或当前首验运行。

## 改动与决定

- 修改后文件 `build/install-fix99/amadeus/windows_release.py`；统一补丁 `build/install-fix99/windows_release.patch`；专项 `tests/test_install_retry.py`；重复对照入口 `build/install-fix99/check_real104.py`。
- 原有 SQLite 锁一直持有，原临时目录与失败清理不变。仅 Windows 的最终目录 rename 收到 PermissionError 且 winerror==5 时，分别等 50/100/200/400ms 后再试，总等待至多 750ms、总尝试至多 5 次；永久拒绝原样抛出。每次重新核源/目标路径、拒目录联接、lstat 确认目标不存在，只调用 Windows 的非替换原子 rename。没有放宽权限、复制覆盖、改用 replace 或重试提取/校验/激活。
- 所交补丁基于源 SHA-256 `58673682d15f83b8f34f95e4cad816dff14a393c30a9d395058275ff30a7fe5d`；副本 `07cfb50d664ade7780f1c087e91f8ee7f82a04c5f5aa8ef4651c73820e5d789e`；补丁 `227a3308e29e8c47189a510ebe0051aa03ff5363dd028c89c91f478863c9b486`。build 下为本机交付工件，未提交。

## 验证与限制

- 专项 5/5 通过：真实暂时占用与恢复且退避期间锁仍有效，持续失败到上限并清理，等待期间目标被占而不覆盖，其他错误（2、32、112）不重试，预先存在的空目标也拒绝发布。命令（PowerShell、仓库根、当前进程专用临时目录）：
```powershell
$env:AMADEUS_TEST_INSTALL_FIX99='1'
$env:TMPDIR=(Resolve-Path 'build/install-fix99').Path
$env:TMP=$env:TMPDIR
$env:TEMP=$env:TMPDIR
python -B -X utf8 -m unittest discover -s tests -p test_install_retry.py -v
python -B -X utf8 build/install-fix99/check_real104.py
git apply --check --whitespace=error -- build/install-fix99/windows_release.patch
```
- 使用冻结的 .104 标准 ZIP，前后 SHA-256 均为 `5809548b59632270c888e86efc202d919bbace45445064a8c92353225f9554a3`，在每次全新仓库内临时根分别用原管理器模块及修补副本安装，核已安装全清单并激活；没有篡改封存的管理器 PYZ。本轮无额外干预对照：旧 4/6 完成，2 次发布原子 rename 返回 WinError 5；修补副本 12/12 完成，其中 3 次首尝返回 5，各在第一次重试恢复。受控保持合成子文件打开：旧 1 次拒绝并回收，修补副本第 2 次成功。持句柄只是复现机制，未定位历史或自然拒绝的持有者。样本不是零失败保证，长占用和真实权限拒绝必须仍失败。
- git apply --check 通过。本路未改真实数据、未启动应用/音频/模拟器、未联网、未部署；没有运行整仓，没有给既有 .104 管理器贴上已修复标签。

## 断点与下一步

- 临时安装和试验进程均结束；交接给主控，保留四件源/测试/对照/差异交付物。主控先复核基线和补丁，集成后不设置 `AMADEUS_TEST_INSTALL_FIX99` 再跑同一专项（此时测试直接针对生产模块），重建新的独立管理器，运行冻结归档安装、回退及整仓验收。既有归档不覆盖。本路已停止。
