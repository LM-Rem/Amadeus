# 2026-12-19 · 双端离线同步

状态：已完成

## 任务与基线

Codex，feat/plan-history，747e07d，暂存、未暂存、未跟踪均空。承接[28](2026-12-19-28-p9-loopback.md)，按成品目标推进跨端改期和删除首验。

## 改动与决定

先接隔离 P9 回环，沿用合成对象和临时目录，不迁移用户数据。另承接[27](2026-12-19-27-build-first.md)，在管理中心从修订、经历首尾按唯一对话 ID 核对来源，防止删除后复用序号误开别的记录。

## 验证与限制

首阶段 python -m unittest discover -s tests -p 'test_p9*.py' -q 通过 16 项。新增 SQLite 双端草稿、回环 checkpoint、单设备撤销和一小时过期；模拟丢写回执、丢 ACK 后还原旧副本、冲突与重开。不部署。

双端窗口已完成，隐藏 Tk 点击改期、同步、删除、恢复通过。首次整仓 322 项中 junction 创建失败及 WinError 10053 各一，沙箱外重跑 323 项通过。管理中心 6 项、目录 4 项、隐藏 Tk 最早/最新原文及回到原窗通过。已将来源 ID 合并进目录查询。

最终 python -m unittest discover -s tests -v 沙箱外通过 325 项，含新增的拉取后并发删除和代次不符测试。P9 专项 18 项通过，Amadeus-P9-Lab.cmd --no-pause 返回 4 条接受事件，python tools/check_docs.py 通过 82 份文档和 66 项决策，git diff --check 与 git diff --cached --check 通过。未做可见窗口视觉检查、强杀、实体 Android、公网、生产配对、真实备份迁移及语音交接，双端只验证合成协议，未接触个人资料。

## 断点与下一步

新增 Amadeus-P9-Desk.cmd、amadeus/p9_replica.py、p9_transport.py、p9_window.py、tests/test_p9_replica.py 与本记录，均未跟踪。其余改动为 P9 服务和演示、管理中心与 Session、目录查询、相关测试、入口与协议验收文档。未暂存、提交、推送，无后台任务。关窗即清理实验，原客户端入口和库结构不变，可独立撤回两组代码与对应文档。

下一步从 [P9 设计](../../P9云端同步服务设计.md) 的旧主冻结与恢复开始，验证旧主停止写入、恢复副本核对撤销后才开放且不会双写。真实部署及切主仍需单独授权。
