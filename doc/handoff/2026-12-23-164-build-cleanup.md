# 2026-12-23 · 清理过时构建产物 #164

状态：已完成

## 任务与基线

- Dot，feat/plan-history，HEAD b8738aa；接手 Git 工作区干净。用户要求缩小约 79.9 GiB 本机项目。只清理 Git 忽略路径，保留产品源代码、配置、模型、素材、数据及当前冻结版本。
- 初始逻辑大小：build 66.006 GiB，assets 9.835 GiB，models 3.094 GiB，.venv 0.975 GiB。硬链接/稀疏文件令逻辑和实际占用不同。

## 改动与决定

- 优先移除旧 TTS 转换与只供计时的 OpenVINO 中间视图、临时 Android 模拟器和中间 APK、下载缓存。保留 stable CPU/merged/raw、训练原始 checkpoint、F1/Kurisu 运行包、Android 签名、正式 #149/#162 冻结槽、当前 Field83 及普通/连接版 APK。

## 验证与限制

- 删除前核对源码硬编码运行路径、构建方式、Git 跟踪路径和进程状态。73 个显式允许目标全在已解析的 `build` 内，核验无重解析点且 Git 中无跟踪文件、无运行中的模拟器。成功清理逻辑 43.43 GiB，项目从约 79.94 降到 36.51 GiB，build 从 66.006 降到 22.58 GiB；D 盘可用空间从 283550294016 增到 314360696832 字节（实际 28.694 GiB）。硬链接、稀疏映像等导致两种统计不同。
- 已删：ov-base / ov-pilot 旧转换目录及四份 benchmark 视图，旧 1.7B 原精度 OpenVINO 中间 .bin/.xml（原素材和当前压缩包保留），UV 下载缓存、LinkClean 合成 AVD 与其 ini、story61/62/63 旧 APK 副本、Android 已解包的工具下载 ZIP 和七个构建目录 raw/aligned APK、class/jar/native 中间件。保留签名文件、各当前已签 APK、Field83 和历史不可重签的独立候选，保留全部低体积冻结 Web 代码包。
- 当前两个 Kurisu 运行清单各 20 文件实际 SHA-256 全部一致；当前主入口 `Amadeus-PC-Synced.cmd --check` #162 通过；模型源、角色私包、稳定 step-0064 checkpoint、Android 签名、正式 #149/#162 ZIP 均存在。文档 568/66 通过；无源代码更改，本轮不重跑整仓/实体测试。未重新产生已清理的历史研究中间件。

## 断点与下一步

- 完成。需要旧 Android 中间件时用 `tools/build_android_preview.py` 复建（原签名保留），已清理的原精度和 pilot 对照可按现有 Kurisu CPU/本机训练文档由本机素材及 checkpoint 复建；不把历史手工签名的 APK 重新构建冒称为原包。不得把当前运行时 `build` 整体删除，也不要触及真实数据目录或当前冻结 ZIP。
