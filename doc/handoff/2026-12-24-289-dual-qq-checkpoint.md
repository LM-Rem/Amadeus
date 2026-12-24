# QQ 双端独立检查点通道 #289

状态：已完成

## 任务与基线

- Dot 子代理，feat/plan-history cb2dc4a。承接 #280/#281/#282/#285，机主已选择双域互证及两端同时回退限制。实际停服务、真实迁移、QQ账号外发、API及收费均未授权；只用临时合成源、假 Tencent 与回环假本机模型。

## 改动与决定

- 新增 amadeus/web_component_qq_peer_checkpoint.py 和 tests/test_web_component_qq_peer_checkpoint289.py。专用 loopback mTLS endpoint（不同于原生同步及 Web路由）复用 #280 已登记两张角色证书 pin、真实签名器和 freshness 约束。签名外壳沿用 hello/confirm 角色许可，body 区分 QQ 独立 domain、独立 QQ grant digest；PC 两次响应绑定请求摘要、随机 nonce 和确切 observation，nonce 单用，有效期30秒，有界挑战缓存。普通同步不会接受QQ专用body，QQ lane 不接收 native 普通数据。无模型、QQ网络、正文或凭据。
- PC 最高保留只含 pair/epoch/approval/sequence/aggregate digest，双份独立目录本地 SQLite 用原子事务更新、既有 OS lease 保证唯一服务、不得隐式创建。由 cloud 正常已提交的 QQ checkpoint 产生；PC已 retain 的较新水位拒接旧云摘要，同水位改摘要拒，单份PC floor旧化或篡改拒；任意冷启/新 CloudCheckpoint 首先要求 fresh peer。若已连续运行遇 PC 不可达，仅沿用本人接受双域离线局限；真实 TLS拒绝/已知回退/权限错误使 lane关闭。尚未观测的网络离线写与同时还原双端全部证据不能凭空独立证明。对新连接不能用先前已签旧回执开门。
- #285 源码加实际可信 mount 接线：正式 owner 另签 `live_config_sha256=auth.digest(live_spec)` 与 `pc_retention_sha256=auth.digest({"path":<PC专用保留绝对路径>,"floor":<PC独立floor绝对路径>})`；live_spec 仅含 `credentials_dir,network_pins,peer_port,peer_lane`。后者为 cloud 发往 PC witness 的固定 #280 mTLS 客户端配置，前者原 QQ 私有凭据目录+固定审批过的 Tencent hosts/IP pin，具体配置不得贴入聊天。真实模板未部署。PC `PCRetention.provision(...,gate,profile,grant)` 只在另批首次安装创建上述签定路径，启动 `with PCRetention(...): PCWitness(gate,retained).listener(server_lane,port=...)`。云须 `mount(..., live=True, live_spec=..., still_granted=...)`；不接受 real live 注入式 transport/secret callbacks、未签这两独立摘要或非可信已配置 ComponentBridgeModel、旧 owner/app 配置不一致均拒。确切路径输入支持另一平台的纯词法验证；只有相应主机实际使用自己的真实路径。实际使用原 `make_pinned_transport` 与旧 private config/secret_reader。
- 真实 cloud 冷启先验证旧冷备/唯一 active 四账本与独立 anchor、原生 #280、签定 PC 固定见证通道新鲜核验；**不得先清队列或递增 checkpoint seq 再核验 PC**。完成 cold fresh 才允许 trusted caller 明确调用 enable() / serve(stop)，构造不连接真实QQ。每一有效 QQ 操作前通过 peer clean observation，完成后同步 PC；peer 拒时保持禁止后续 external，网络临时断开且既有连续 authority 才保留。动作进行中 ledger dirty，外发 guard 不伪称此时能产 clean hash；仅用已 active peer proof、同一 gate/fence/authority、原先已冻结 checkpoint 与唯一写锁验证，收尾后生成新 clean receipt。并发新QQ事件繁忙时原协议拒并由 gateway安全重连，绝不已发自动续发。付费、主动、语音、sticker仍关闭。
- #282/#286 正式进程仍未安装这些 lane/凭据/owner 签权；不得自行现网恢复。单个业务程序不可以自行签 live grant 或挑 PC 路径。不提供 grant/epoch 到期后的自动续签、重置或恢复脏库路径；正式长时日用续约/恢复须独立核对当前最高值，旧 grant 不跨版本复用。保留旧 QQ 账本，任何真数据和文件路径须经授权。

## 验证与限制

- 初版 Win/WSL 专用 mTLS + #285 关联共5/5（31.312s/15.364s，其中同一#285 fixture 类被 unittest 自动发现重复；已消除重复）。新实际挂载接线后 Win/WSL 各3/3（99.318s、10.415s），实际合成 PC/ECS #280 签权、#281 两冷备、#285 原QQ账本及实际 QQ 专用 mTLS 两次挑战真实 fake Tencent 一新消息落原生且量化 seq 推进；已发 reply 一条，旧IDs/预算未变。PC最新表示不含正文/原始ID；同seq错 digest、旧 cloud、已用 confirm 拒；PC floor 回退、断开 PC（新冷启拒/当前运行连续允许）实测。最后另加实际 owner签定 PC路径拒另建，最终 Windows、WSL 专项各1/1（53.329s、4.053s）通过。
- 仅合成的不同进程/真实固定叶证书；未部署两物理机器 lane，不访问真实 Key/原QQ账号，无真实QQ/TTS/云/API/冷备迁移、SSH、实际公网送达。回环注入 fake HTTP 与 fake Ollama，真实生产路径只可由已批准独立安装者接线。不是实际日用 QQ 已恢复。

## 断点与下一步

- 最终双平台纳入新 PC 路径约束测试通过，源码已交主控冻结，不再修改。#282/#286 后续由授权的实际安装者显式提供真独立PC checkpoint目录、固定双证书/本地桥与上述 signed spec，先确认原QQ旧writer全冻结、旧配置不可变及双域fresh，再另批一次最短真实QQ文字验收。PC确知的较新QQ水位前回退拒，双节点同时还原仍有已确认局限。没有当前明确许可不启动这些真实路径或 QQ provider。
