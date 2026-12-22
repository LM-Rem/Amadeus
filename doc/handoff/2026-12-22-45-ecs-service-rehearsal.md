# 2026-12-22 · ECS 合成回环服务运维候选

状态：已完成

## 任务与基线

- Dot 子代理，feat/plan-history@ba7fe80。承接 [#41 ECS 回环](2026-12-22-41-ecs-loopback.md)、[#39 私域预检](2026-12-22-39-private-host-preflight.md)、[#36 协调](2026-12-22-36-private-pair-coordination.md)；当前工作区有并行改动，全部保留。
- 在本机制作新的非 root 常驻服务演练包；原 #31 ZIP 固定，不部署、不启用付费 API、不使用真实资料。主控维护索引。

## 改动与决定

- 开工：读取交接、运行入口与打包校验代码；范围仅限新增运维工具、模板、测试与说明。

## 验证与限制

- 起点：#41 真实 ECS 合成 HTTPS 回环通过；常驻单元尚未实机测试。

## 断点与下一步

- 构建本地候选、验证单元和受控重启；补记录与下一步命令。

### 阶段 A：候选材料

- 独立打包器、systemd DynamicUser 单元、固定回环服务入口、合成写读验证、停机备份脚本和部署/回退说明已建立；没有改动旧 ZIP。仅在普通用户临时目录执行端到端和单元语法门禁，不在本机安装系统服务。

### 阶段 B：定向验证与交付

- 最终包 `build/ecs-service-rehearsal/48a82e4609336393/Amadeus-ECS-Service-Rehearsal.zip`：513568 B，SHA-256 `48a82e4609336393afdf684ff5de3560356c4c8d1a6e2240515c190a590a6fcc`；内层原 ZIP `16459ab019ceee6ec77906dfab3c32eeffa742a7d6d90db02b06855b47acd714` 不变。操作者看 [RUNBOOK](../../deploy/ecs-service-rehearsal/RUNBOOK.md)。默认不开机启动、不连外网、不放行端口、不部署真实资料、不含密钥。
- 构建命令：`python -B -X utf8 tools/build_ecs_service_rehearsal.py`。固定文件白名单和日期，连续打包逐字节相同，摘要不符的内包拒绝。新建未跟踪项在 deploy/ecs-service-rehearsal、tools/build_ecs_service_rehearsal.py、tests/test_ecs_service_rehearsal.py、此记录；build 产物被忽略。不变更已冻结模块、默认启动入口或现有源代码。
- 实际复现冻结监听器在 Linux 收到请求后快速重启时遇到端口仍占用；仅新 Linux 入口使用 SO_REUSEADDR 允许 TIME_WAIT 后重绑，未启用 SO_REUSEPORT。验证在已有监听者时新进程仍失败。Windows 旧行为、冻结 ZIP 没有变化。
- 当前命令：`python -B -X utf8 -m unittest discover -s tests -p test_ecs_service_rehearsal.py -v`：Windows 3 个通过，1 个仅 Linux 的用例跳过。相同命令通过 `wsl -d Ubuntu-26.04 -- python3` 运行：4/4 通过。普通 UID 1000，在 Linux 临时目录解包，systemd 259 校验单元语法，sh -n 检两个脚本；三次启动真实冻结服务，独立临时 TLS 验证、合成日程写入/重启后恢复、备份精确配对通过、旧快照不匹配最新可信检查点被拒。没有访问 ECS、没有在 WSL 运行安装/备份的 root 脚本。整仓测试留给并行集成；主控补齐并行索引后复核 `python -B -X utf8 tools/check_docs.py`：402 文档、66 项决策、本地链接及 JSON 通过。
- 真 ECS：父任务报告 #41 独立主机回环和瞬态非 root systemd 已通过；本包的 DynamicUser、systemd 常驻、LoadCredential、内核策略与停机备份脚本尚待真机操作，不能计为已通过。无真实 API、角色、移动网或异地恢复证据。

### 最终断点

本路没有运行中进程。已获准上传及使用 root 对此 ECS 新建专用配置后，核对上述外层摘要，再按 RUNBOOK 依次执行 `sh ./prepare.sh`（只安装）、手动 start → 合成 write → restart → read → stop → 停机备份。无须用户提供任何密钥。失败保持离线；不能把旧检查点当作最新或覆盖当前库。母任务维护交接索引。未提交、未推送。
