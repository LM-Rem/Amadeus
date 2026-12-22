# HTTPS 公网入口：先回环，后审批

当前状态：**备案办理中，不能上线**。本目录提供独立 Nginx 配置与上线前检查，不修改 DNS、安全组、防火墙、证书信任、系统服务或已有网站。不为任何供应商申领证书，不触发付费 API。用于 [统一 Web 候选](../../amadeus/web_unified.py)，不转发历史 #31/#45 合成主机。不要把 Python 服务本身监听到公网。

> **备案前 IP 高位端口过渡方案（2026-12-22）**：依据 [ADR 0026](../../doc/adr/0026-备案前公网IP高位端口HTTPS接入.md)，备案通过前可使用 [ip_edge.py](ip_edge.py) 渲染 `#85/#88` 专用的公网 IPv4 + 高位端口（如 `18443/TCP`）Nginx HTTPS 反代配置，操作步骤见 [ECS-IP-DEPLOY.md](ECS-IP-DEPLOY.md)。下方域名 443 审核条款与 `edge.py` 契约保持不变。

## 现在可做的事情

从项目根目录运行：

```text
python -B deploy/https-edge/edge.py review deploy/https-edge/pending.example.json
python -B -m unittest -v tests.test_web_https_edge
```

第一条返回 JSON；示例结果必须是 `blocked`、`applied=false`、退出码 2。第二条默认运行配置与路由契约验证；Linux 有 Nginx/OpenSSL 时，还会用临时私有目录、两张独立合成证书、两个 127.0.0.1 端口开展真实代理与登录、写日程、退出测试，完成后终止该临时进程。若 Nginx 不在 PATH，可用 `AMADEUS_TEST_NGINX` 指向已验证的发行包二进制。绝不把示例私钥添加到系统信任库。除测试使用的 Nginx 及 OpenSSL 外无运行时新依赖。项目 Python 服务不依赖 Nginx；离线无代理时仍可使用旧回环入口。测试版本 Ubuntu 包 Nginx 1.28.3（BSD 二条款），不是推荐将旧版本上公网，实部署时选受支持且有当前安全更新的发行版版本。

`render-loopback --port 18443 --upstream-port 18791` 只把演练配置打印到标准输出。用于本机隔离测试的域名固定为 `amadeus.test`，TCP 目的固定为回环。400/403/404/413/421/429 表示请求已被拒，不应关闭证书校验或放宽路径。线上暂时没有域名可访问。

## 入口协议与边界

- HTTPS 边缘只认可配置的精确域名。无匹配 SNI 不握手，错误 Host 拒绝。允许 GET 同源或无 Origin；所有 POST 包括登录必须来自配置的 HTTPS Origin。应用端的 Host/Origin 仍固定回环，代理校验后才改写为该内部 HTTPS Origin。内部证书使用单独 CA 并带 DNS SAN `amadeus-upstream.internal`；供本机诊断时另含 IP SAN 127.0.0.1。不复用公共网站证书、节点 mTLS 或早期试点的短期证书。
- 只转发根页面、两份静态文件、会话/设备、日程与历史、文字、明确列举的计算和语音/接续业务路径；校验原始方法和路径，不做前缀放行。新功能需单独复核；不开放模型资源、节点同步、worker、诊断、原生管理接口，或其他本地预览；例如只在电脑核对证据的 `/memory`、`/api/memory/*` 不对公网。普通用户的会话退出/设备撤销仍由业务服务鉴权。反代不赋予管理权限。
- 向上游仅重建 Host、受信 Origin、请求类型/长度、CSRF、浏览器 fetch 元数据、当前统一服务专属 `__Host-` Cookie；不传客户端任意转发头、Authorization、Referer 或父域其他 Cookie。后端仍验证会话和 CSRF。后端的独立口令仅由本人在主机的受限服务配置中保存，不写入模板。禁用正文、媒体与点击路径的访问日志，限制正文 32 KiB、来源连接数及频率；登录额外按直连 IP 限制。无 CDN/前置代理场景；新增代理必须重新评审 IP 限流的来源。
- 不重放写请求，不缓存私有内容；保留业务 CSP 并增加仅限同源的外层策略与防嵌套头。云端角色资产尚未批准，故不开放 iframe 或资源通配符。证书、Cookie 和口令不会被打印。反代防护不代表已完成全站安全审计、防大流量或服务可用性实测。

## 备案完成后仍须独立复核

1. 提供预期子域名，由持有人确认备案已获批且适用于阿里云华南接入；实名认证或提交中不是通过证明。只新增该子域名，不覆盖根域名、既有 A/AAAA 或网站。在开 DNS/流量前确认具体服务器、443/TCP、时段、允许源、增量成本与撤回方式，获取**新的明确授权**。
2. 锁定已经测试的统一候选、专用账号与单独回环端口，验证服务器本机登录→写入→退出、备份实恢复、迁移回滚及防火墙现状；其中的一项通过不等价于其他项。节点 mTLS、模型 API、云库和静态角色资源不经公网转发。生产浏览器用可信域名证书，后端依旧只监听 127.0.0.1。避免启用任何收费附加服务。
3. 单独批准并准备受信任证书方案。若用 ACME DNS-01，可在运营商支持且获授权后仅委任 `_acme-challenge.<子域名>` 的 TXT 范围；不使用覆盖整个主域名的 AccessKey。于 CA 测试环境演练续期、核对 SAN 和到期时间、验证新配置后再平滑重载，保留可回退的未过期证书；失败时告警、保留旧证书而不是禁用 TLS。未来要启用续期定时器须独立批准。不要为了证书签发擅自开放 80；本方案不对外监听 HTTP，也不改其他子域名的 HSTS。
4. 将计划文件放在仓库外，仅记录实际域名、状态与已确认事项；不得填口令、证件号或 API Key。示例的 `pending` 在接入审批核实后才可改为 `accepted_for_aliyun`；`approved_listener` 是明确获批的 `<准确域名>:443/tcp`。各布尔值需有对应实际证据，不能靠把 JSON 全填 true 获得授权。所有条件满足后 `review <plan>` 也只会给 `ready_for_operator_review`，不会联网核验或替你部署。
5. `python -B deploy/https-edge/edge.py render-reviewed <plan> --upstream-port <端口>` 只输出新的**待人工复核**配置，拒绝时标准输出为空。审核稿仅供 IPv4 直连、专用干净的 Nginx 实例，拟议唯一对外应用端口 443/TCP；不支持把全配置覆盖到已托管其他站点的 Nginx，不支持 CDN、IPv6/AAAA 或 HTTP/2。证书和信任固定为专用配置目录相对路径 `edge.crt`、`edge.key`、`upstream-ca.pem`；私钥限读，操作日志不要收集敏感信息。检查现有端口是否冲突、后端名称和证书、专用服务权限与进程限制；先在隔离目录执行 `nginx -t`。短期 HSTS 只发给该主机，不使用 includeSubDomains/preload。
6. 单独授权部署并通过移动网络实测后再记为公网通过：手机不装 VPN，确认证书有效和域名正确，未登录不能读，登录后写一条合成日程、关闭电脑仍可在手机读，注销后不可再读。确认其他既有网站未变。电脑关机时真实模型 API、付费上限、异地恢复、声学延迟需另验。

**回退**：先撤销本次对 443 的专用公网授权，停本次新入口，不动其他网站/SSH/工作台。再恢复本次子域名原记录（DNS 有缓存），保留备份和业务数据库，清除/撤销为本次新增的证书 DNS 凭据及会话；若部署失败，不擅自改回旧冻结包或用 HTTP 替代。根域名、公网证书及云端安全组当前均没有变动。

技术参考：[Nginx HTTPS 代理及上游验证](https://nginx.org/en/docs/http/ngx_http_proxy_module.html)，[请求速率限制](https://nginx.org/en/docs/http/ngx_http_limit_req_module.html)，[默认 TLS 主机拒绝握手](https://nginx.org/en/docs/http/ngx_http_ssl_module.html#ssl_reject_handshake)，[Let's Encrypt DNS-01](https://letsencrypt.org/docs/challenge-types/#dns-01-challenge)。
