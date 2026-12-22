# 2026-12-22 · 独立 ECS 合成回环首验

状态：已完成

## 任务与基线

- Dot，feat/plan-history@ba7fe80。承接[独立候选包验收](2026-12-22-34-web-host-integration.md)与[私域连接本机预验](2026-12-22-36-private-pair-coordination.md)；保留现有未提交修改。
- 用户已购独立阿里云 ECS（华南，2 核 2 GiB，40 GiB 云盘），拟采用外部 LLM 与 TTS API 以降低服务器配置费用。实际 API、预算、网络接入和真实资料迁移尚未获准；本轮只运行已冻结的合成回环验收。

## 改动与决定

- 生成忽略目录内的传输包 `build/Amadeus-ECS-Loopback-Test.zip`，151613 字节，SHA-256 `dd9fd91fa629cd37a5d62cba060e250c0d0d9c4b1400740ac5a20e901d7acce9`。仅含 #31 冻结候选 ZIP、`tools/build_web_host_candidate.py`、`research/clients/web_host_smoke.py`。本机复核全部三项原字节一致；未打入私人数据、密钥或角色、模型资源。冻结候选未改。
- 用户经 Workbench 自行上传并从临时目录以 `nobody` 权限运行；我方未取得远端登录凭据，未开端口或改设置。

## 验证与限制

- 用户于 12:52（UTC+8）回传只读检查：Ubuntu 26.04.1 LTS，x86_64，Python 3.14.4，OpenSSL 3.5.5，内存总计 1.7 GiB、可用 1.1 GiB，未启用 swap；根盘 40G/已用 2.5G/可用 35G。
- 12:57 用户回传实机执行 `runuser -u nobody -- python3 -B -X utf8 -m research.clients.web_host_smoke --bundle Amadeus-Web-Host-Candidate.zip --sha256 16459ab019ceee6ec77906dfab3c32eeffa742a7d6d90db02b06855b47acd714 --openssl /usr/bin/openssl`。外层传输包散列 OK，返回 `ok=true`、相同冻结候选散列、35 文件、Linux、`isolatedLoopback=true`、`certWithoutTrustDenied=true`、`fixture=fixture-b`、`singleProcessNoPC=true`、`revokedAndLoggedOut=true`、`stateSurvives=true`、`parts=3`、`pcmFrames=24960`。
- 此为独立云主机自身的真实合成回环通过（用户执行并回传结果），不是外网/移动网验收、真实 API/TTS、Live2D、跨主机同步、持续服务、压测或生产发布。脚本测试进程与临时合成库由脚本清理；上传 ZIP 与解压代码可留待复验，不含测试密钥。无源码改动，本轮不重复整仓单测（上轮 952 通过/1 跳过）；运行文档校验及 Git diff --check。

## 断点与下一步

- 已完成独立主机回环闸门。需要单独确定远端最小权限运维方式（Workbench CLI 或 SSH）、私人设备网络接入/信任来源、隔离测试范围和费用上限；不允许直接将 #31 回环候选反代至公网。后续先完成可安全部署的私域候选与 API 适配（合成测试优先），再按[实机验收指南](../第五阶段实机验收指南.md)验手机移动网与双向同步。未迁移真实数据，未调用付费 API，未提交或部署常驻服务。
