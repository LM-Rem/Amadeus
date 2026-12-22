# 2026-12-22 · ECS79 日用候选真实主机回环验收

状态：已完成

## 任务与基线

- Dot，feat/plan-history@ba7fe80，承接 [#79 离线发布候选](2026-12-22-79-daily-service-candidate.md)，用户 15:19 明确批准在原 ECS 的独立回环环境安装、登录、模拟语音、备份及重启测试；不启用公网、真实供应商、持久真实 Key，不触碰其他服务，不自动启用。

## 改动与决定

- 固定本机包 `build/daily-service79/416f12ae7cab3787/Amadeus-Daily79-Offline.zip`，793531 B，SHA256 `416f12ae7cab3787590e118fe5032fcc879f16c0bf2084f16cc31b56eef66a51`；运行时摘要 `16204f5e4a2f7b61266b0287575626b798031dbf709c855c161f234610abffb8`。通过既有授权 Workbench，仅上传已核验的固定代码包；准备只读回环探针，不接触真实凭据。

## 验证与限制

- 完成时补充真实服务器结果、停止状态和未验证项。所有日程和对话仅合成。

## 断点与下一步

- 等待上传和主机独立预检。

## 真实安装第一阶段（15:25 UTC+8）

- 首次旧文件会话过期；重新通过已有免密 Workbench 登录同实例后，固定 ZIP 与本机合成探针 `research/clients/ecs79_loopback_smoke.py` SHA256 `dfa2159567206805de42df473b38462b3182a233a06227b5e9d991b6332ba9f5` 成功上传，远端 `/root/amadeus-daily79-stage.KORfq1` 0700 独立校验双 OK。无模型、用户历史或 API Key。目标目录、专用账户、端口和单位全不存在；创建无登录无 sudo 的独立静态用户 `amadeus-d79`，`prepare.sh` 及内 ZIP 摘要 OK，未启用自动启动。旧单位不动。
- 本地临时 TLS 自签 7 天，SAN 127.0.0.1，证书校验通过；新随机测试口令和 TLS 私钥均未回显、root:root 0600。初始化独立三库成功，首次停机备份 ID `ddd2f41171a320a99222de72f53bd451`。
- 初次 systemd 启动 Type=exec 短暂 active 随后 exit1，未监听、未执行合成业务探针。实际限制 MemoryMax=256MiB、IPAddressDeny=0.0.0.0/0 ::/0，IPAddressAllow=127.0.0.1/32，User/Group=amadeus-d79，UnitFileState=linked。仅针对新服务日志。
- 受限、禁止网络的同类 transient `check` 精确定位 `web_provider_service.protected_dir` 拒绝。真实 systemd 259 对静态服务 UID999 提供 root:root 0550 目录、root:root 0440 nlink1 文件，其 Linux POSIX ACL 仅 root owner 与 named uid 999、mask R-X/R--；group object 和 other 均 0。原程序只接受 0500/0700 且拒绝一切 group mode bits，在真正 LoadCredential 的 ACL 语义下误拒。进一步只读诊断只输出 mode、uid/gid、ACL，不读凭据内容。
- 状态保持停机：MainPID=0，18779 无监听；ActiveState=failed（上一次退出记录）；所有瞬时诊断完成并收集、不持久。#81 子代理在本机修正严格 ACL 识别；旧冻结包/账本不变，不以 chmod、更改用户组、关闭 sandbox 或扩大授权绕过。待新兼容 runtime slot 严格通过离线 tests 与 systemd，再由已批准同轮范围内换代码槽（不改变数据）继续验收。

## 修复槽与真实验收完成（15:32 UTC+8）

- [#81](2026-12-22-81-systemd-private-credential-acl.md) Windows 2 通过/3 Linux 专属跳过；WSL 5/5，真实本机 systemd 固定名称与私有挂载、旧槽拒开/新槽 TLS 认证通过。子代理独立复现并经安全审查，只兼容此专用服务的只读 systemd credential 挂载、root:root 和精确当前 UID ACL；没有放宽普通目录、组权或状态库权限。
- 新纯 runtime ZIP `build/daily-credential81/3a548e5e47a588f8/Amadeus-Daily-Runtime.zip`，738352B，SHA256 `3a548e5e47a588f884f90206274ecfb85d0b5ad4b6293224aa5d3466823b33e7`。远端独立 SHA OK，停止状态下用原 ops79 `stage`/`activate --expect 16204f5e4a2f7b61266b0287575626b798031dbf709c855c161f234610abffb8` 成功，旧代码槽保留，原独立 AMF1/预算/检查点不动。旧槽已知在真实 systemd 拒开，不宣称其回滚后能提供服务。
- 实际 systemd 单元启动后仅 `127.0.0.1:18779` 监听，PID 的真实 UID 与 amadeus-d79 一致。合成探针首次通过：`syntheticAgenda:true, segmentWithoutConsentDenied:true, oneMockWav:true, duplicateDenied:true, textCountDelta:0, ttsCountDelta:1, logoutDenied:true, paidRequests:0`。证书受信校验，不使用 -k。未读取或使用真实 API Key、音频/历史、用户资料。
- 停机新版备份 `e7b3b531babeb3c591eada7cba241e05`，仅检查恢复 `verified_inspection_only`，旧备份 `ddd2f41171a320a99222de72f53bd451` 被拒。再次真实 systemd 启动，合成日期 2039-06-03 及对应来源历史保留，持久计次不变，退出后再访问 401。没有物理设备/真实供应商音频、正式数据或跨机恢复。
- 末次停止：ActiveState=inactive、SubState=dead、MainPID=0、UnitFileState=linked，18779 无监听，`IPAddressDeny=0.0.0.0/0 ::/0`、只允许回环，256MiB 限制，真实 provider 配置与 Key 文件不存在。未启用自启或公网，未调整原有 ECS45/ECS60、DNS 或安全组。保留隔离测试代码、状态和检查备份，真实生产仍需独立授权与备案。
- 下一步：备案期间继续 #82 费用保守预留与安全集成，线上 TTS 再试及真实常驻模式仍需新授权。
