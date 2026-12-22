# ADR 0026 · 备案前公网 IP 高位端口 HTTPS 接入

2026-12-22 · 已采纳。用户确认在域名 ICP 备案完成前，允许通过 ECS 公网 IPv4 + 高位端口 HTTPS（如 `18443/TCP`，由独立 Nginx 反代）访问阿里云百炼 `#85/#88` 单人日用服务（北京地域 `qwen-flash` + `qwen3-tts-flash`，5 元/月软预算）。本 ADR 仅放开备案前的过渡访问入口，不取消 [edge.py](../../deploy/https-edge/edge.py) 域名 443 生产门槛。

## 选择与前提

- **国内机房现实**：未完成 ICP 备案时 80/443 端口可能被阻断，因此过渡入口选用 `1024–65535` 高位端口（推荐 `18443/TCP`）。
- **最小暴露面**：后端 Python 服务（`service88.py` / `web_daily_provider85.py`）仍严格仅监听 `127.0.0.1:18779`，不得直接绑定公网地址。外部流量必须先经独立 Nginx 终结 TLS、校验精确 `Host`（`<IP>:<PORT>`）与 `Origin`（`https://<IP>:<PORT>`）、白名单路由（含 `/current76`、`/provider73` 及对应 API）和速率限制后，再经上游 TLS（`upstream-ca.pem`）转发至回环上游。
- **不透传转发头**：反代使用 `proxy_pass_request_headers off`，仅重建受控请求头与单一合法 `__Host-amadeus_daily85_<UP>` Cookie，严禁透传 `Forwarded` 或 `X-Forwarded-*`，保证后端既有直连回环安全门禁继续成立。
- **IP TLS 握手特性**：字面 IPv4 地址在 TLS 握手中不携带 SNI（RFC 6066），因此 IP 入口模板不启用 `ssl_reject_handshake`，要求外层证书包含 `IP:<公网IP>` SAN（可购买/申请公网 IP 证书，或使用用户自建私用 CA 签发并仅安装在自有设备）。
- **费用边界**：`capFen: 500`（5 元/月）为软预算估算，供应商延迟停用不等于严格金额硬封顶；须同时在百炼控制台配置月预算告警/限额并定期对账。

## 替代方案

1. **私人组网（Tailscale/WireGuard）**：无需暴露任何公网端口或处理公网 IP 证书，但需要在手机和电脑额外安装组网客户端。用户本次明确优先浏览器直连公网 IP。
2. **等待 ICP 备案后直接开域名 443 入口**：复用 `deploy/https-edge/edge.py`，但会阻塞备案期间的真实手机/跨网体验与百炼接口实测。

## 迁移与回滚

- **迁移至正式域名**：ICP 备案通过并完成域名解析与证书审批后，使用 [deploy/https-edge/edge.py](../../deploy/https-edge/edge.py) 渲染并启用 443 域名入口，复验通过后停止 IP 边缘 Nginx 并删除安全组的高位端口规则。
- **回滚**：任意时刻停止 IP 边缘 Nginx 并在阿里云安全组收回 `18443/TCP` 入站规则，即可立即恢复为纯 ECS 回环状态，不影响 AMF1 业务库、同步库与费用账本。
- 操作步骤见 [ECS-IP-DEPLOY.md](../../deploy/https-edge/ECS-IP-DEPLOY.md)，实现工具为 [ip_edge.py](../../deploy/https-edge/ip_edge.py)。

## 补充决定：取消本地次数门禁（2026-12-22）

- 用户明确决定移除本地请求次数门禁（原 `DAILY=2 / MONTHLY=5 / PROCESS=2`）与软账本 `disputed` 自动锁死，改由用户自行在阿里云百炼控制台通过预算管理控制费用与用量。
- 实现方式：新增单人自控日常入口 [web_daily_live.py](../../amadeus/web_daily_live.py)，保留全部安全边界（仅回环 `127.0.0.1:18779`、登录鉴权、`__Host-amadeus_daily85_18779` Cookie、CSRF、单 IP 出口锁定、百炼北京固定域名）；同时完整保留既有 `#85/#88` 代码槽和历史数据库文件不删，随时可切回原 `service88.py` 入口。

## 补充决定：私用 ECS 登录后自动托管 Live2D 角色包（2026-12-22）

- 用户确认单人私用场景下直接将私有 `.av86` 角色包存放在 ECS（**绝不提交 Git**），位置为 `/var/lib/amadeus-daily79/private_avatar/role.av86`（`amadeus-d79:amadeus-d79 0700/0600`）。
- 仅通过需登录鉴权的 `GET /api/live-avatar-pack` 提供（未登录严格 `401`），前端主页面通过 `ArrayBuffer` 零拷贝传入不透明沙盒 `iframe`，继续执行 33 件 SHA-256 严格核验后全屏渲染；删掉该文件即回退为本地手选模式。
