# 2026-12-22 · 日用同一服务的受控供应商配置

状态：已完成

## 任务与基线

- Dot 子代理，feat/plan-history@ba7fe80。承接 [#79 运维](2026-12-22-79-daily-service-candidate.md)、[#81 ACL](2026-12-22-81-systemd-private-credential-acl.md)、[#82 费用](2026-12-22-82-offline-cost-reservation.md)、[#83 单次 TTS](2026-12-22-83-dashscope-tts-shape-live.md)。保留其他并行修改，根维护索引。仅本机，不部署、读真实 Key 或出网。

## 改动与决定

- 和 #84/费用任务对接，将同一 AMF1 的固定北京模型与逐段语音、授权策略和严格凭据读取集成，默认不调用供应商；构建和实际开通分开。

## 验证与限制

- 没有常驻付费授权；百炼自动停用有延迟，本地已知上界和计次也不是实际人民币硬停保证。

## 断点与下一步

- 本轮向用户提供的是**离线候选，不是已上线**。[运维与模式手册](../../deploy/daily-service85/RUNBOOK-85.md)。默认无模型/网络调用；无需用户现在购买、授权或配置任何服务。将来在真实 ECS 启用需要新的维护授权、备案（对公网）、私有网络出口和明确费用/数据范围决策。

## 汇总交接

- 保留 #79 原始来源及 #84 四文件冻结副本，#81 固定 systemd root:root 专用 ACL 原样保留。#85 的主服务新增默认模拟、strict-tts、soft-text、soft-text-tts 四个明确模式。后两者保留 AMB1、在同一个 AMS1 消费；语音逐段单独确认、停止不补发。未经确认的模式/到期配置/普通 DNS/多种费用库拒绝。软预算在页面明确提示可超额。
- 已整合 #86 的可选**仅本机**浏览器角色载入、#87 用量与对账、#88 停机维护和独立锚点、#89 逐段软语音回执；未收到用户常驻付费授权。本包不包含模型、引擎、真人音频、数据库、凭据或证书，不自动启用网络、安装或重启。
- 可重建：`python -B -X utf8 -m tools.build_daily_service85`。外包 `build/daily-service85/bbc07503d64836d6/Amadeus-Daily85-Offline.zip`，899776 B，SHA-256 `bbc07503d64836d60db04c02d8820ef4e70761a12568493e03c7efc0b6574acc`；内层 `Amadeus-Daily85-Runtime.zip`，SHA-256 `db72bdbf85ca9a8c1db5b4453fae8f1b1b95ddc554d0023f1b7e3a7d39a6d4c6`。Windows/WSL2 两端逐字节一致。原 #79/#81 哈希未变。
- WSL2 非 root：`python3 -B -m unittest tests.test_daily_provider85 tests.test_daily85_packaged` **7/7**。独立临时目录从 ZIP stage/activate/init，首份停机备份前拒绝运行；按包的 HTTPS 用户入口登录、生成模拟双语结果、逐段拒绝重复，停机建立软账本、重新作独立备份后才能重启。未配置正式只读 resolver 的付费模式拒绝。其他专项用真实回环 HTTPS 登录以及合成供应商回包，验证严格语音、软文字、软文字＋软语音共享同库、缺失回执阻塞等。
- WSL2 真实隔离 mount/network namespace：只读 hosts 与 files-only NSS 接受；增设 DNS fallback 拒绝（无外网）。目标 ECS 上 cgroup-BPF /32、互联网 TLS、费用首单及连续生产运行、公网证书和手机移动网仍未验证。真实地址变化不自动重解析，需人工核查；本地金额模型/回执不能保证供应商账单封顶。
- 下一代理：本地无需重复完整发行验收；优先仍未完成的成品功能。若以后单独授权 ECS 验收，先**完全模拟＋回环＋停机备份**，核对已安装 #79/#81 维护轨道和新 floor；不要原地重建已有库或退回不理解新版费用的旧程序。
