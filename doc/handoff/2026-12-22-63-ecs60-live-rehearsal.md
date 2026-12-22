# 2026-12-22 · ECS60 统一云节点真机演练

状态：已完成

## 任务与基线

- Dot，feat/plan-history@ba7fe80，承接 [#60 独立运维包](2026-12-22-60-unified-ecs-service.md)，用户 14:15（UTC+8）授权 Workbench 在原 ECS 中安装并启动、重启、停机及备份独立 ECS60 合成服务；不动 ECS45、不设自启、不开公网、不调用真实 API。

## 改动与决定

- 本机验证外层包 `build/ecs-unified-service/ee0ce4d9fec10e48/Amadeus-Unified-ECS60.zip`，747891 B，SHA-256 `ee0ce4d9fec10e48ebd55abdd36169388a4a87188ba0253746bf7b34f0dd24df`。上传到专有暂存，远端独立校验，再按 `deploy/ecs-unified/RUNBOOK.md` 进行权限及存储核验。凭据不回显。

- 14:24 用户确认可以继续；原文件管理会话过期，重试失败且远端无文件。刷新既有 Workbench，使用已有免密连接重新认证同一 ECS；新会话上传成功。只上传固定代码包，无用户资料、模型、录音或真实 API 密钥。远端 root 0700 专属暂存 `amadeus-ecs60-stage.0vPDM8/bundle`，独立 SHA-256 校验 OK 后执行 `prepare.sh`，只登记两个专用手动单位与初始信任锚；未改 ECS45。

## 验证与限制

- 本机及远端包摘要一致。14:15 Workbench 检测到用户在操作备案，暂停；用户让出后完成上述上传。
- `systemctl start amadeus-unified60-init.service` 初始化独立 AMU1/AWS1/AMB1 三文件，服务启动后 UID/GID 61507 非 root，限制 MemoryMax 256MiB、IPAddressDeny IPv4/IPv6 全域除 127.0.0.1；唯一监听 127.0.0.1:18760。
- 临时探针仅用服务器自签信任证书及本地生成的运行凭据（不打印口令），未登录 /api/state 401、正确登录得到 Secure/HttpOnly cookie，节点为 cloud、unified_preview true、memory_sources false，compute 与 voice 都为 mock。第一次探针使用非 UUID `op_id` 获 400（正确拒绝），改正后写入合成日程 `ECS60 synthetic fixture` 2034-04-08 成功，退出后 401。
- 停机后调用固定版本 RequestBudget，合成预留 text 一次，共用余量变 0，tts 被 budget_exhausted 拒绝；没有引入真实供应商对象或发送网络请求。初次直接引用 release 路径未命中模块而无写入，改用已核对代码槽的 verify_slot 路径成功。三文件备份 ID `648d4c8c7bbc7bf9e101446a0a55206b`，恢复为隔离检查副本 verified_inspection_only，未覆盖活库。
- 重新启动时由 systemd 载入独立最新锚；同一合成日程 ID/日期读回，重新退出后拒绝访问。停机再次读取预算累计，text=1、tts=0、余量=0。新备份 ID `cc416a99f921feedad637c1642cb53b4` 检查通过，旧 ID 拒绝。实际复启通过，但非异地灾备/真实用户数据恢复/生产代码迁移。
- 末次 `systemctl show` ActiveState=inactive, SubState=dead（前次亦核验），MainPID=0, UnitFileState=linked；18760 无监听。不删除演练专用状态和备份，不启用开机运行。不访问公网、不调供应商、不设置 DNS/安全组。

## 断点与下一步

- 真机演练完成并停机。下一步需真实 API 供应商及费用控制授权；网站仍待用户完成 ICP 备案及公网部署授权。角色资产与麦克风的本机候选另行整合。
