# 2026-12-22 · 备案前公网 IP 高位端口 HTTPS 边缘与百炼 #85/#88 部署准备

状态：已完成

## 任务与基线

- 执行方：Antigravity；分支：`feat/plan-history`；起始 HEAD：`1dc4fbc`；前序记录：[104](2026-12-22-104-daily99-e2e-flow.md)。
- 接手时已有改动：#104 的 `amadeus/web_successor_read99.py`、`tests/test_web_successor_read99.py`、`deploy/successor99/review99.json`、`doc/项目开发路线图.md`、`doc/handoff/README.md`、`doc/handoff/2026-12-22-104-daily99-e2e-flow.md`（均保留，未提交）。
- 用户新决定（2026-12-22）：
  1. 后端采用阿里云百炼现成栈 `#85/#88`（`qwen-flash` + `qwen3-tts-flash`）；
  2. ICP 备案完成前使用 **公网 IPv4 + 高位端口 HTTPS**（如 `18443/TCP`，Nginx 反代）；
  3. 本轮授权预算档位为 **5 元/月软预算**（`capFen: 500`）。
- 范围限制：只补齐仓库内 IP 边缘配置生成器、ADR、部署操作手册与自动化测试；不改动既有域名模式 `deploy/https-edge/edge.py` 契约；不接触真实 API Key、口令或私钥，不直接操作云主机，不提交/推送 Git。

## 改动与决定

- 新增 [ADR 0026](../adr/0026-备案前公网IP高位端口HTTPS接入.md)：记录备案前公网 IPv4 + 高位端口 HTTPS 方案、前提、安全边界（后端仍仅绑 `127.0.0.1:18779`、禁透传 `Forwarded`/`X-Forwarded-*`、无 SNI 故不启用 `ssl_reject_handshake`、要求 `IP:<公网IP>` SAN）、替代方案与迁移/回滚路径。
- 新增 `deploy/https-edge/nginx-ip.conf.in` 与 `deploy/https-edge/ip_edge.py`：仅打印待审核 Nginx 配置到 stdout，支持 `render-ip`（严格校验公网 IPv4 与 `1024–65535` 高位端口）与 `render-loopback`；白名单放行 `/current76`、`/provider73` 及其 API，精确映射 `__Host-amadeus_daily85_<UP>` 单值 Cookie 并透传 `X-Amadeus-Submit`，上游 TLS 强制校验 `upstream-ca.pem` 与 `proxy_ssl_name 127.0.0.1`。保留 `edge.py` 原有域名 443 契约不变。
- 新增 `deploy/https-edge/ECS-IP-DEPLOY.md`：面向阿里云控制台与 Ubuntu 26.04 ECS 的完整可执行部署、首验与回滚清单（`soft-text-tts`、`capFen: 500`）。
- 新增 `tests/test_web_ip_edge.py`：离线契约/边界测试 + Linux 非 root 且含 `nginx`/`openssl` 时的真实 Nginx + `web_daily_provider85.open_service` 回环联测。
- 更新 `deploy/https-edge/README.md` 与 `doc/项目开发路线图.md`，增加指向 ADR 0026 与 `ECS-IP-DEPLOY.md` 的说明。

## 验证与限制

- Windows：`python -B -X utf8 -m unittest -v tests.test_web_ip_edge tests.test_web_https_edge` → **Ran 8 tests in 0.290s — OK (skipped=3)**（离线契约 5 项全过；3 项真实 Nginx 联测因需 Linux `nginx` 二进制跳过）。
- WSL Ubuntu：`python3 -B -X utf8 -m unittest -v tests.test_web_ip_edge tests.test_web_https_edge` → **Ran 8 tests in 1.860s — OK (skipped=3)**（WSL 已装 `/usr/bin/openssl`，但未安装 `nginx` 二进制，故 3 项真实 Nginx 联测跳过）。
- 文档与格式检查：`python tools/check_docs.py` → `482 documents, 66 unique decisions, local links and JSON OK. 204 web URLs counted, not fetched.`；`git diff --check` 与 `git diff --cached --check` 无空白错误。
- 未测项与边界：本机与 WSL 未安装 `nginx`，故 `LiveIpEdgeLoopbackTest` 待在已装 Nginx 的 ECS 或 Linux 测试机实测；未接触真实百炼 Key、未实际修改 ECS 安全组或启动公网服务；`capFen: 500` 为软预算，非硬金额封顶。

## 断点与下一步

- 本轮仓库侧准备已完成，无后台运行任务。
- 用户接手第一步：按 [ECS-IP-DEPLOY.md](../../deploy/https-edge/ECS-IP-DEPLOY.md) 在阿里云控制台与 ECS 依次完成安全组 `18443/TCP` 放行、百炼期初状态核对、两套独立证书准备、`#85/#88` 后端 `soft-text-tts` 初始化与启动、运行 `ip_edge.py render-ip` 生成 Nginx 配置并执行 `nginx -t` 与首验。若需要在 ECS 上由代理协助排查，仅贴非敏报错日志，勿贴 Key、口令或私钥。
