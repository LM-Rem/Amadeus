# 正式组件 Web：既有 IPv4 高位 HTTPS 边缘候选 #306

> **仅离线候选，未部署。** 旧 `ip_edge.py`、`nginx-ip.conf.in` 和正在使用的原边缘配置原样保留。本页不能替代正式迁移、机主签批、现有地址确认或实际切流授权。不打开新公网端口、域名、DNS、备案相关入口或安全组。本渲染器只接受已获准使用的**公网 IPv4 高位（1024–65535）HTTPS 端口**，若现场核实实际为 443 或其他范围，需重新独立审议，不能擅自改变现有链接。

## 1. 为什么不能把旧模板直接套到新内环

原 #149/#189 的 `amadeus-daily85_…` Cookie 与旧路由同 #282 的组件原生 Web 不同。新日用 ECS 服务只监听 127.0.0.1（#305 拟用 19444，以现场签批为准），新 Cookie 为 `__Host-amadeus_pc_<内环端口>`（服务签发、Secure、HttpOnly、SameSite=Strict、Path=/、无 Domain）。公网浏览器登录后自动保存新 Cookie；旧会话不会迁成新会话，须重新登录。Nginx 不将原 daily85、任意其它 cookie、外部 Host/Origin 或未经许可的请求头交给新服务。

同一获准公网 IPv4:端口可转到新内环 HTTPS，而业务、同步、QQ、付费、签权仍归实际新程序与独立机主许可。两个 TLS 身份分别核对：原既有公网入口证书/私钥用于公网上下行，内环独立服务证书使用其可信 CA（`upstream-ca.pem`）与 127.0.0.1 名称核验，不能把任意 CA、未验证连接或 HTTP 回落当替代。本候选不载入任何现有实际凭据。

## 2. 路由开放范围（每一个精确方法与路径）

|配置模式|边缘允许的范围|实际约束|
|---|---|---|
| `internal` | GET `/`、`/live.css`、`/live.js`、`/visual128.js`、`/reflection127.js`、`/api/session`、`/api/state`、`/api/live/settings`、`/api/live/status`、`/api/devices`；POST login/logout、agenda、delete、history、live/memory/query | 内环实际会话、CSRF、双向见证门禁始终有效，不提供外部推理与媒体调用。|
| `shared-pc` | 基础 + POST `/api/current76/new`、`show`、`stop`、`speak`、`/api/live/settings` | #293 已签 Web/QQ 共用本机算力、源绑定语音，QQ 仍单向网关自身授权；不暴露 QQ 收发接口。|
| `formal-web` | 基础 + GET `/formal-web`、`/formal-web.js`、POST `/api/formal-web/open`、`close`、`text`、`speech`、`stop` | #286 独立正式 owner Web 掛载，登录后当前对话控制；不是共享 QQ 自动推论的权限。|

- 默认**不公开任何 worker**。若 PCBridge 用已批准的 SSH 本地转发访问 127.0.0.1:内环端口，则边缘无需开放 Worker。只有用户明确继续使用同一个旧公网认证路径、独立授权新 PC grant 并确认公网 worker 范围时，才可显式 `--allow-existing-pc-bridge`，且仅 `shared-pc` 或 `formal-web` 中的单一路径 `POST /api/live/pc-bridge/exchange`。边缘要求独立规范 URL-safe Bearer、没有 Cookie、Origin、Referer、CSRF、Sec-Fetch-*、角色租约或转发声明；内环再次校验签名 grant、精确 bearer 摘要、节点/模型权重与顺序。不会用普通网页的登录身份领取 worker 作业。其他内环同步/见证/QQ 端口必须保持不对公网开放。
- `formal-web` 与 `shared-pc` **默认拒** `/api/formal-web/paid/review`、`/paid/send`。只有独立已签云文字计费许可和边缘实际公开授权才渲染 `--allow-reviewed-paid-web`。#313 的 `shared-pc` 配合 #311 只增加 GET `/formal-web`、`/formal-web.js` 和 POST `/api/formal-web/open`、`close`、`paid/review`、`paid/send`，不增加旧独立页面的 `text`、`speech`、`stop`，不改变共用 QQ/PC 原工位。边缘开路不是消费授权，真实服务仍核对同一会话的本轮文字、逐次确认、独立预算、真实工位可用性与撤销状态，不自动收费、不传历史、不重试。既往旧签权仍要求认证离线；未知状态需要另一份明确签权。本候选无真实计费调用。
- 独立签批角色资源及新正式 #309 内环支持后，才可渲染 `--allow-reviewed-avatar`，仅 GET `/api/live-avatar-pack`（唯一 `X-Amadeus-Avatar-Lease`）、`/live-stage-frame`，POST `/api/live/avatar/authorize`、`check`、`release`。仅转过内环实际绑定的普通本人短租约，无法凭路径访问文件目录。保留上游真实 ETag、no-store、无 gzip 及 stage `X-Frame-Options: SAMEORIGIN`、sandbox / 同源 frame-ancestors、父页 frame-src；其他页面继续保留其严格 CSP/XFO。未获实际角色与跨端分发授权时保持关闭。已送达浏览器的字节不可承诺物理收回。#254 测试只使用合成空壳，不代表真实角色已搬到 ECS。
- #313 的 `--allow-reviewed-asr` **默认关闭、与角色/付费/worker 独立，只适用 `shared-pc`**。需要机主先签 #309 云至相同本机工位 SenseVoice 草稿权限，再单独允许该既有公网浏览器端点；仅 POST `/api/live/asr`、精确 `application/octet-stream`、`X-Amadeus-ASR-Consent: recognize-current-pcm-draft-only`、同源、会话与 CSRF。只接16 kHz 单声道 PCM16，≤960000字节（30秒，内环核偶数长度）；该路径 Nginx 单 IP 并发2、正文缓冲960 KiB而非临时文件、45秒读取上游上限。仅根页 `/` 上游已经明确返回 `camera=(), microphone=(self), geolocation=()` 时保留该确切 Permission-Policy；其余页面、角色 stage 与未签 ASR 的默认仍全部禁止。识音只在浏览器本人明确操作时交付同一授权 PC worker、返回可编辑草稿，不自动提交对话，不产生记忆、付费或文件缓存；工位掉线或撤权拒绝，无云转录回退。实际浏览器麦克风提示和权限另验。
- **始终不公开** admin 管理、私密会话、同步/见证、QQ 私有路线、其他计算 worker、ASR 以外的视觉/屏幕/摄像头路径。不得因为本机可用就扩大公网路由。默认边缘 Permissions-Policy 禁摄像头、麦克风、地理定位；worker 仍独立默认关闭。

允许的方法只匹配 Nginx `$request` 的原始请求行，GET/POST 与确定的路径、HTTP/1.0/1.1。编码变体、query、路径别名、absolute URI、额外方法均拒。真实 Host 必须原 IPv4:端口，POST Origin 必须完全相同（独立 worker 无 Origin）；只把明确公共同源 Origin 转为内环 `https://127.0.0.1:端口`，Host 固定重建，常见 Forwarded、X-Forwarded-*、X-Real-IP、原地址重写或 Proxy-Authorization 注入拒绝，所有其它未列名原始头不转发。不同浏览器会话与重复 cookie 不合并；真实服务继续核独立 cookie/CSRF/签权。边缘不把公网身份当内部授权。

正文普通 JSON ≤32 KiB，独立 worker ≤4 MiB；显式启用时仅 ASR 路径额外接受上述受限二进制。拒编码/transfer/expect 与不合要求的方法长度及负载类型。login 限速、每 IP 连接/请求界限、语音50秒、本机文字130秒（覆盖内环 90 秒推理与可选 25 秒计划），无上游重试、无响应缓冲/持久缓存、不记录正文/访问日志，2核2G ECS 正式长时实测尚未完成。实际服务进一步限权限、模型、音频和业务容量。

## 3. 离线渲染与候选准备

可立即只输出回环测试配置：

```console
python -B -X utf8 deploy/https-edge/formal_ip_edge306.py render-loopback --port 18443 --upstream-port 19444 --profile shared-pc
```

现场经授权核**原既有**公网 IPv4:高位端口后才允许输出正式候选（以下是命令形态、不是实际地址/端口；渲染不执行部署）：

```console
python3 -B deploy/https-edge/formal_ip_edge306.py render-existing --public-ip <原已批准IP> --port <原已批准高位端口> --upstream-port <已批准内环端口> --profile shared-pc --reuse-exact-existing-listener
```

按真实签批附加前述各自开关，未签一律不要附加。输出固定名 `edge.crt`、`edge.key`、`upstream-ca.pem` 由授权管理员在新的私有独立 Nginx 配置前缀准确放置（原公网证书身份不变、内环 CA 独立）。不读或打印私钥内容，不用外部自动证书服务。新 Nginx 仍须非 root 服务用户、受控配置和临时目录权限（`client-temp`/`proxy-temp`/`fastcgi-temp`/`uwsgi-temp`/`scgi-temp`）、不可任意更换上游绑定。保存逐文件配置和证书公开摘要、候选配置 SHA 与审定包、明确 owner 授权，不修改旧模板。实际环境由管理员获批后在独立目录运行纯配置检查 `nginx -t -p <独立前缀>/ -c nginx.conf`，通过不等于上线。

## 4. 正式切流顺序与回退约束（待批准）

1. 主控先核真实现网已批准 IPv4:高位 HTTPS 的绑定、原旧 edge 单元、原 TLS 身份和用户可达性；若不匹配本候选约束，停止，不测试新的公网端口或更改安全组。保留原服务配置、旧单元和回退证据，明确生产旧路径与待迁移的新状态域。
2. 先按 #280/#281/#282/#283/#288/#305 完成授权的双端停写、原件和冷备保留、配置校验、双向签批、内环恢复与实际浏览器授权路径验收。新 app 仅回环监听，独立同步/见证/QQ/内部 worker 保持隔离。若原 `amadeus-ip-edge.service` 已按 #283 永久 mask，必须保持，不覆盖旧 unit/不解除 mask；新边缘使用另一个独立 unit（例如 `amadeus-component-edge306.service`，此处未创建、更未启用）。
3. 提交准确同一原 `IPv4:port`、拟选 profile及独立开关、可信公开证书和内环 CA、已审核包摘要、原维护及回滚方案给用户。**另行确认后**，在维护窗口切同一地址端口（不能在另一公网端口提前开口）。禁止外部回源到旧写入者，禁止未获批准的网络、DNS、域名与安全组改动。现场手机公网重新登录、普通日程/问答与已签允许语音/角色/worker各自验收，查看跨端实际同步及恢复，原连接可重新登录即可。
4. 如果失败，先保持旧写者与旧 edge mask、关闭新流入并保存新双端数据库和已用/撤回/QQ收据。如果已发生新写或未知发送，向前修复新边缘，不自动恢复旧码/旧源码数据。只在两端证明无新写、消费、撤回或未知外部副作用且用户再批准，按原退役记录整体恢复原路径/单元/地址；不要单独打开指向冻结旧库的代理。未真实生产切换前，本候选无影响。

## 5. 验证方法

`python -B -X utf8 -m unittest -v tests.test_web_formal_ip_edge306 tests.test_web_formal_ip_edge313`。Linux 真 TLS 使用本机已有 `nginx` 或 #51 已核固定 Ubuntu 发行包（仅在自清理临时目录解包，绝不安装），新造临时测试证书及合成业务。测真实正式签名/mTLS 内部浏览器、cookie/CSRF、Host/Origin/精确路由、篡改/伪转发/错误上游 CA 拒绝，#286 签权 PC 模型/语音、#293 真实合成共享普通 Web/QQ worker，以及 #254 已授权合成短租约与舞台策略。不访问真实服务器、真实角色媒体、付费服务或真实模型；不会用合成回环测试宣称实际手机、公网或长效生产验收。

#313 扩展验收用现有合成签名 #311/#293/#309 真实共享运行时与真实 Nginx HTTPS；worker 直接使用真实内环，不因公开草稿/付费面板暴露公网 worker。分别核默认关闭、独立开关精确范围、真正会话/CSRF/Origin/PCM上限及重复确认头、付费核对未调用与逐次确认/撤权、草稿无记忆入账及已排队撤权，以及 QQ 独立继续。外部提供商、QQ 网络、模型结果均为合成替身，无实际调用。
