# 2026-12-24 · 双端正式固定信任及候选计划 #328

状态：已完成

## 任务与基线

- Dot，feat/plan-history，HEAD cb2dc4a；承接 #327，保留全部现有工作区改动。本人21:58批准双端已确切审阅信任清单的安装及规划，不启动服务/模型/QQ。

## 改动与决定

- 仅配置、固定信任、双端候选计划。PC原件管理员隔离，云两原件同卷保护；现有冷备完整。

## 验证与限制

- PC信任c29ed336…b4e3c；云d9462bae…8c325，已核根指纹。先核保护权限、实际材料副本、冷备摘要与固定配置，再生成plan-candidate。

## 断点与下一步

- 需要实际管理员Windows终端和云root SSH TTY；不应用计划、不启服务，计划产生后本人另确认。
- ECS已通过实际root SSH TTY固定信任安装及plan-candidate，31原话、旧助手0、无外部通道、started=false，计划摘要已固化于私有审阅区。旧PC配置权限保护后不再读取该配置，用已验证同一严格SSH目标。
- PC首轮预检因 Windows PowerShell5.1 ConvertFrom-Json 管道包装数组而误计数，尚未创建任何目录/信任配置。保留原失败回执；r2直接赋值，实际WinPS5.1非管理员同一21项清单解析通过，待本人执行。
- 本人22:02执行r2成功，PC实际管理员固定信任已安装，21项冷备/检查副本逐SHA，真实 plan-candidate 成功。Windows实际捕获命令stdin TTY=true。独立复核两侧固定安装文件摘要与已审批文件相同；两端计划同一pair/epoch/capture，31条，旧助手0，外部通道0，started=false。云旧三服务保持 masked/inactive。
- 下一步需本人批准两端精确plan摘要才执行 prepare-candidate 的实际新叶创建，再进行真实运行账户最小权限移交及后续签批。未开服务、未调用模型、未发QQ、未使用付费。
