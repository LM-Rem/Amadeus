# 2026-12-22 · 独立 ECS 常驻服务启动与停机备份实测

状态：已完成

## 任务与基线

- Dot，feat/plan-history@ba7fe80。用户 13:09（UTC+8）明确允许本轮 ECS45 独立合成库、专用 /opt、/etc、systemd 单元的安装、启动、重启、停机备份；验后停止，不开公网、不设开机启动、不产生新增付费、不改其他服务。承接 [#45 运维候选](2026-12-22-45-ecs-service-rehearsal.md) 与 [#42 API 协调](2026-12-22-42-ecs-api-coordination.md)。

## 改动与决定

- 从本机上传固定外层候选 `build/ecs-service-rehearsal/48a82e4609336393/Amadeus-ECS-Service-Rehearsal.zip`（513568 字节），SHA-256 `48a82e4609336393afdf684ff5de3560356c4c8d1a6e2240515c190a590a6fcc`，ECS 核对 OK；复制至 root 专用临时目录再解压，不复用旧候选。18767 无监听，`systemd-analyze verify` 通过；出现既有系统 xfs CPUAccounting 已废弃警告，不属本项目单元。
- 按已授权 RUNBOOK 执行 `prepare.sh`；安装只创建专用代码目录 /opt/amadeus-ecs45、独立 /etc/amadeus-ecs45 及 /etc/systemd/system/amadeus-ecs45.service 链接，生成本机隔离临时口令和 CA/证书材料（不读取、回显或上传）。动态身份服务受限，MemoryMax=268435456、IPAddressDeny=0.0.0.0/0 与 ::/0、IPAddressAllow=127.0.0.1/32。无需额外软件、未改安全组、防火墙及全局信任。

## 验证与限制

- Workbench 真实终端：安装后 load=loaded、active=inactive、unit=linked（未启用）。随后 start，TLS 严格用本机证书访问，核对唯一监听 127.0.0.1:18767，进程 UID/GID 均 64427（非 root）。`probe.py write` 返回 `ok:true, fixture:ecs45, action:write, verifiedTLS:true`。第一次 curl 在进程准备前短暂拒绝，定向重试成功，非无条件忽略证书。
- 执行 `systemctl restart`，首个 curl 同样在端口未就绪时拒绝，随后定向重试成功；`probe.py read` 返回 `ok:true, fixture:ecs45, action:read, verifiedTLS:true`，同一合成日程还在。停止后确认 inactive 且端口无监听，再运行 `backup.sh` 返回 `format:amadeus-web-restore-checkpoint-v1, status:verified_offline_candidate`。独立备份目录与信任检查点目录均在本机 root 专用演练路径下；仅验证离线副本及最新独立检查点，不代表真正生产数据回灌或异地容灾。
- 最终 `systemctl show ...` 为 ActiveState=inactive、SubState=dead、UnitFileState=linked、MainPID=0；`ss -ltn 'sport = :18767'` 只有标题。保留已安装但停止的合成演练单元和备份，以供后续明确授权的复验；无开机启动、无实际 API、无公网和私人资料迁移。
- 同轮本机整仓 983 项：981 通过、2 平台限定跳过，耗时 199.034s；402 份文档、66 项决策、git 工作及暂存差异检查通过。常驻演练测试不等价手机移动网或生产上线。

## 断点与下一步

- ECS45 演练已关闭，无常驻监听；保留隔离合成库和备份。下一步先让 API、浏览器与私域节点成为同一可交付候选，核对私网授权方式、手机设备与证书、费用和供应商配置；需要另行授权实际网络连接与真实模型请求。
