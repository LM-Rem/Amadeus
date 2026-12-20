# 2026-12-20 · P9 具名端点验收前置

状态：已完成

## 任务与基线

- Dot 子代理，`feat/plan-history`、HEAD `92eef11`，无暂存。#65 已完成真 APK 回环和编辑运维；#66 Windows 收口；#63 Pocket 并行状态保留。不改变既有 Windows/Pocket/USB 或 Field Check。
- Q33/Q45/Q50：只补实际的远端试点前置——核对预期的具名 TLS 服务、原账本及手机编辑角色。正式私域/实体移动网均未授权接入。

## 改动与决定

- 独立验收工具：显式提供仅合成的命名端点配置及临时证书；.test 名称是标准 TLS SNI 与校验证书身份，不做 DNS 查询，所有连接固定 127.0.0.1。保留 #64 回环 HTTP Host 合同，不启真实远端支持。
- 固定检查端点存活、同一代次及 `mobile-fixture` 的 `reschedule-appointment-v1`，不能拉取日程或写入/撤回。已验 #64/#65 工件、实现和手机 App 不变。

## 验证与限制

- 开工读 AGENTS、规格、协议、#65–66 和实际 Git。预定只验证真实 #64 TLS + WSL 合成，拒错名/CA/代次/身份；本轮不是远程连通、生产证书运营或手机移动网络。

## 断点与下一步

- 实现独立命令及只读文档，拿真实已验 #64 从临时目录做最小合成复验，记录环境、结果及自有进程清理。

### 实际新增的入口

- `amadeus/p9_named_trial.py`：`profile-check --profile …` 不访问网络，`probe --profile … --material …` 明确使用本机 127.0.0.1。配置固定 `amadeus-editor.test`、端口、已核对的 32 位十六进制代次和公证书 DER CA 摘要；标准库 TLS 校验标准链、固定名称，并要求证书有同名明确 DNS SAN，不接受仅通配符或 CN。保留固定回环 HTTP Host，只访问 health/checkpoint，不拉取或提交任何日程，也不自动使用系统信任、代理、DNS 或重导。
- [操作和复验](../../P9-具名端点验收.md)。没有重建、覆盖 #64/#65 服务工件，或加能力给现有 App。通过只证明已选定的合成端点身份，不代表正式部署。

### 验证与收尾

- Windows 定向 `test_p9_named_trial.py` 4/4，实际离线 CLI 对正确配置返回 0、错误名称返回 3；覆盖严格 JSON、数值回环、固定 SNI、显式 SAN、CA 和作用域。
- `python3 -I -B research/clients/p9_named_trial_smoke.py --bundle build/p9-editor-bundle/Amadeus-P9-Editor.pyz`，现有 Ubuntu-26.04 WSL 普通用户，实测退出 0。固定原 #64 工件（SHA-256 `e2bfee50ab1116bb13c9599240a60742dca41064a1ea1da93b696366d0b177b3`）。正确 DNS-only SAN 使用真实 mTLS 校验通过；同 CA 签发但真实 DNS SAN 不匹配的证书、错误 CA 摘要、错账本代次、旧读证书和非允许名称配置均拒。两次回环服务正常退出，原生临时目录及证书清除。未触及实体手机、现实数据/域名、私域路由或生产。
- 只跑这条小前置的定向测试；未重跑全仓、语音、手机仿真或原跨端故事。没有新的连接常驻、计划任务或后台进程。未暂存、提交或推送，Field Check 和 #63 保持原状。下一次若获授权做私域接线，先明确独立环境和实际候选客户端接入条件，再做真正电脑关机和运营商移动网；现在无需用户操作。
