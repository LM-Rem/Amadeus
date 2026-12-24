# 2026-12-24 · 正式内环 Web 既有 IPv4 HTTPS 边缘候选 #306

状态：已完成

## 任务与基线

- feat/plan-history cb2dc4a，接续 #149/#189 日用高位公网 HTTPS、#282/#286/#293/#294/#301 与 #305 新组件两个内环，用户希望保留实际日用公网入口。只准备新独立候选和真实合成 TLS 代理验收，不改变原 `deploy/https-edge/ip_edge.py`、`nginx-ip.conf.in` 或原服务、实际地址/端口、实际凭据、现网/SSH、用户资料/真实角色、模型及付费；实际切流需另批。保留所有其他代理改动，未提交、未推送。

## 改动与决定

- 新增 `deploy/https-edge/formal_ip_edge306.py`、`nginx-formal-ip306.conf.in`、[新边缘运行说明](../../deploy/https-edge/FORMAL-IP-EDGE306.md)、`tests/test_web_formal_ip_edge306.py`。渲染 stdout only。正式只接受已存在且经另行核对批准的 literal 全球 IPv4 高位 HTTPS 原端口，显式确认原监听地址，内环可选择 #305 拟定19444或同一实际绑定；不假定公网地址，若实际不是高位端口须另议。独立回环 profile 只绑定127.0.0.1。无任何域名/备案/安全组、新公网端口、自动签发或服务安装动作。
- `internal` 默认严格新普通浏览器 GET/POST exact；`shared-pc` 仅加#293普通Web文字、读回、停止、来源绑定语音、设置；`formal-web` 单独加#286已签 Web挂载页面和 open/close/text/speech/stop，default 不开付费。单独`--allow-reviewed-paid-web` 才渲染两个收费的核对/确认发送 opaque 路由，仍依真实owner限定、预算/独立逐次同意。**默认不开放worker**：如沿已批准 SSH 本地访问内环无需任何公网worker路径；只有原同一公网PCBridge服务仍被用户另获明确核准且新PC授权时，可独立`--allow-existing-pc-bridge` 仅开放 `/api/live/pc-bridge/exchange`，必须是规范 Bearer，无 Cookie/Origin/Referer/CSRF/Sec-Fetch/Avatar lease 等浏览器身份；内环独立验证实际签名 grant、bearer 摘要、节点与模型权重、序号。所有其他worker/同步/见证/QQ/admin/private/ASR/vision 均阻。独立可选 #309 角色路由 `--allow-reviewed-avatar` 仅两 GET、三 POST，唯一 pack lease 头透传，仍依真实内环已安装批准；ASR/视觉公网不开。无路径文件授权、不分发真实资源。
- 上游是严格 127.0.0.1 HTTPS，固定重填 Host 和经过原值精确核对的Origin、Nginx 独立 upstream-CA 和IP身份验证，无备用上游/HTTP回落。原始精确方法和请求行匹配而非规范化 URI，可拒 query、编码别名/路径变形、错误Host及Origin、实际重复Origin/授权及session。旧 `__Host-amadeus_daily85...` 不用，新 `__Host-amadeus_pc_<upstream>` 后端Secure/HttpOnly/Strict/Path=/ cookie直传且只允许该名唯一token。常见 Forwarded/X-Forwarded/URL重写等伪造头直接拒绝，所有未列名头不传。角色授权 stage 保留实际上游 SAMEORIGIN、sandbox、frame-ancestors self、父页frame-src，pack 保留原ETag/no-store、关闭gzip，不叠全局 DENY 或降低 CSP。普通 JSON32KiB，隔离 worker4MiB，登录/每IP并发请求有界，文字130s/语音50s；不上游重试、不响应缓存、不记录访问或正文。
- 运维说明保留旧edge unit永久mask并使用未来独立新unit名，不先开启其他公网端口；先真正授权迁移/双向互证/内环验收，再独立确认同原准确公网 authority、证书身份、renderer SHA、真实角色/PC/付费范围、恢复边界。若任一真实新写/撤回/消费/未知副作用，不自动反切冻结旧数据或旧服务；未发生新副作用且双端证实并经用户另批才可原操作回滚。本轮没有安装任何 unit。

## 验证与限制

- WSL Ubuntu 26.04 普通用户确实无系统 nginx 键入入口；复用 #51 既存已核 Ubuntu 1.28.3 缓存（SHA `2e3aa6266ddb327feebc7e32e2e9c2c02fab7f9d5ca4cd34f5bf7f044568bb80`），只在自清理临时目录 `dpkg-deb -x`，无安装/下载。每个临时 Nginx `-t` 后，仅绑定127.0.0.1，独立当次TLS证书，退出终止自己启动的进程。
- `python -B -X utf8 -m unittest -v tests.test_web_formal_ip_edge306` Windows 7项（3通过/4仅非root Linux真实Nginx跳过，0.056s）；WSL 7/7（9.219s）。前一次实际 TLS 四项已过；仅静态断言将基础 GET `/api/live/settings` 与共享型 POST 同名混为一谈，修为方法/路径精确集合并加强重复凭据、大小写严格Origin后再验全部成功。
- 实际 Nginx→真实 #282/#286 signed/mTLS 合成内环：未认证拒、登陆Cookie正确、CSRF/错域/重复Origin/重复Cookie（含两头及tab）、跨渠道伪Bearer/X-Forwarded/Forwarded/URL注入拒、未开放的真实可用后端路由拒/旧cookie与转义URI拒、超正文限制、普通日程新增/核对/删除/源查、注销；错误上游 CA 返回502且内环未新增session。另 #286 独立正式Web 挂载真实签权PCBridge，浏览器凭据不能代替worker，重复及错误Bearer拒绝，实际 PC作业wire获得合成双语文本和固定WAV，付费路径关闭、logout使worker失效。#293 共享普通Web文与语音、fake QQ签权/排队撤消与另一授权仍可使用，实际经过新 Nginx。#254 合成角色：未登录/未授权拒、短租约、重复lease拒、原包字节、ETag/no-store、stage适当安全/CSP、release后旧pack/stage拒、logout。均为真实TLS协议的临时合成测试，不调用真实语音模型、QQ网络、付费或读取真实角色包。
- 未测实际公网/实体手机、实际ECS证书/ACL/既有地址、真实并发性能、#309正式生产挂载后的现场体验、用户最终切换。测试得到的是边缘与所选已存在组件契约，不冒充至今正式发布或源包冻结。若后续 #309 新支持ASR或vision，必须独立批准确切路由后才扩边缘范围。

## 断点与下一步

- 候选与双平台专项完成；主控纳入后续源包 allowlist 和正式安装预检（若拟交付，须列这三个独立 deploy文件，不能改旧冻结）。真实地址和部署需要另批，原线上旧边缘/业务一律不动。
- #309独立正式角色挂载可复用本模块严格可选lease白名单；默认不开声画/worker之外的其他路由。若未来用户明确持续公网worker而非SSH，仍须核原真实授权与新签权。
