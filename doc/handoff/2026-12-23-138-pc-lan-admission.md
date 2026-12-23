# 2026-12-23 · 电脑独立局域网准入

状态：已完成

## 任务与基线

- feat/plan-history，HEAD 9e25e5d，接续 #131–136，保留已有未提交工作。
- 以成品为目标；本机合成验证，暂不执行实际部署、付费和设备操作。

## 改动与决定

- `amadeus/web_lan.py`：新增不可变 `ReplicaAdmission`、精确客户端清单（最多八个、必须包括不同于服务器的一个 RFC1918 地址）及标准 OpenSSL/Python TLS 的内存握手核验。无需 HTTP/DNS 访问来验证服务器证书确实匹配所选 IP SAN；不安装 CA，不代客户端信任。
- `amadeus/web_live_replication.py`：同一 AMF1 PC HTTPS 入口默认仍绑定 127.0.0.1；显式 `--allow-lan --bind <固定私网IPv4> --allow-client <精确来源>` 才在该网卡提供原日程/普通私密/媒体功能。新连接在 TLS 之前核对内核 accept 来源；不从请求头提取 IP。LAN 浏览器 Cookie 另绑定其登录来源，即使两台均获准，也不能复用另一台的会话。坚持 Host、Origin、CSRF、独立口令与直连，拒绝代理上下文字段。
- 联测发现原 #134 的 ASR handler 内部写死回环，因此即使显式开放 LAN 和 ASR，也会出现“UI 可录但 reserve 404”。经主控另行同意，仅在该 PC server 确实挂载同一 ASR 实例、并通过其精确来源政策时放行；无新 policy 的旧入口仍回环。JS 权限提示、确认/票据与草稿边界不变。没有服务端角色文件分发、云复制或私人数据迁移。

## 验证与限制

- Windows **26/26**、WSL Ubuntu **26/26**：`python -B -X utf8 -m unittest -q tests.test_pc_lan_admission tests.test_web_replica_asr134 tests.test_pc_offline_dialogue tests.test_web_lan`。本轮 6 项包括默认/不完整/含糊/公网配置拒绝；DNS/CN 错误而非 IP SAN、错误地址及 LAN 随机端口拒绝；真实 CLI 和新 CA-kit 叶证书；两台获准客户端各自登录与未列来源未进入 TLS；Host/Origin/CSRF/代理拒绝、无角色下载、未启用 ASR 时拒绝；完整可选模型/两种语言、TTS、日程、舞台与经过确认的 ASR 私密草稿链。
- 所有实际监听和拨号仅 127.0.0.1；测试在 TCP accept 元组与绑定系统调用边界模拟选定家庭地址，TLS 实际核验的是选定的虚拟 LAN IP 而不是 127.0.0.1。所用临时证书、PCM、模型输出均为合成；正常 AMF1、业务处理器、TLS、Cookie/源绑定与请求认证是真实代码。未把虚拟网卡证据写成手机真机或真实 Wi-Fi 的验收。未部署、无收费、未改防火墙/路由/信任。

## 断点与下一步

- [电脑副本局域网准入](../电脑副本局域网准入.md)包含确切参数、TLS 和设备信任的区别、IP 不是设备身份、退出和现场验收边界。角色文件每台浏览器自行选择，不因 LAN 开关泄露电脑素材。
- 当前本地候选完结，不要求用户现在开手机/防火墙。今后明确授权并有可信 Wi-Fi/手机时，另测实际路由、防火墙和手机证书安装（不把忽略证书告警当验证）。如源码更新须重新冻结新候选，不修改 #136 的归档/摘要。未暂存、未提交、未推送。
