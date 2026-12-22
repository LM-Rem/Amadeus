# 2026-12-22 · 独立主机 Web 候选运行入口

状态：已完成

## 任务与基线

- Dot 子代理，feat/plan-history@ba7fe80。核对 AGENTS 与[第五阶段指南](../第五阶段实机验收指南.md)，保留现有未提交修改。
- 候选不依赖另一个电脑进程；仅回环 HTTPS、合成资料、模拟文字与演示音。禁止公网/LAN、生产凭据、真实模型/角色、部署与提交。

## 改动与决定

- 对齐包和验收入口：`python -B -X utf8 -m amadeus.web_host_candidate --db PATH --cert CERT.pem --key KEY.pem [--port 8767]`；口令独立变量 `AMADEUS_HOST_PASSWORD`，不支持指定网络接口或节点。
- 新建 amadeus/web_host_candidate.py；复用标准库 TLS 1.2+ 和 Web 会话，候选口令不可复用旧 Web/PC/同步口令，要求精确同源 POST，Cookie 为独立的 Secure、HttpOnly、SameSite=Strict、__Host- 分区名称。
- 只开放固定浏览器路由，禁用同步、内部算力交换、角色及接续；不返回同步占位状态，不启动节点对端。无需另外启动电脑模型进程，固定 mock fixture-a/b 和演示音。
- 主库 AMH1 与既有 W1/W6/PC 类型互拒；web.py 的私有副本工厂仅从本候选调用，原数据库标识和默认分支不变。保留独立候选本地 ledger，与库成对进行隔离运维，不等于生产迁移。

## 验证与限制

- `python -B -X utf8 -m unittest discover -s tests -p test_web_host_candidate_runtime.py -v` 5/5（最终版本）。Windows 使用现有 OpenSSL 派生临时证书，客户端以显式可信 PEM 验证；未信任证书失败，授权边界和能力列表正确。实际仅启动一条候选 CLI，通过两会话看合成文字/日程，读分段 RIFF，重启恢复且同 op 不重复记账。拒绝误用现有数据库，测试原字节未变。
- 原副本测试 14/14；原独立电脑 TLS 测试 7/7。Git 定向 diff 检查没有差错，仅换行提醒。#31 另报告同一制品在 Ubuntu 26.04 WSL 的合成回环 HTTPS/重启成功，详见[候选制品](2026-12-22-31-web-host-package.md)。

## 断点与下一步

- 本路已完结，临时进程与文件清理，无部署、无提交。下一步按[主验收路线](../第五阶段实机验收指南.md)和[制品回环实测](2026-12-22-34-web-host-integration.md)继续；回环不证明独立供电、手机网络、生产 TLS 或真实首音性能。
