# QQ 同库正式接管准备 #285

状态：已完成

## 任务与基线

- Dot 子代理，feat/plan-history cb2dc4a，承接 #189/#249/#255/#262/#281/#282。实际 QQ 接管、API、语音/主动消息、凭据读取均未授权；仅隔离工程。其他未提交源不改，未提交或推送。

## 改动与决定

- 新增 amadeus/web_component_formal_qq.py 与 tests/test_web_component_formal_qq285.py。#282 原QQ文件/冷备和旧 writer 栅栏继续封存：通过 #281 两份 reciprocal 冷备核验、正式 #280 profile、#282 准备报告的实际 capture+八 hash+pair，独立 QQ owner 签名（沿用 #280 已登记的加密 PKCS8 密钥、单独域和明确签确摘要；绑定 app/owner、pair/epoch、四账本摘要、原冷备和独立新 active/anchor 路径、模型/本地路线、时间窗）。不读取真实凭据或自行授权。
- provision 显式新目录逐字节创建唯一 active 四旧账本，不初始化新空账本、不改旧份；原收据/处理ID/QQ云已用额度、主动账本、owner 绑定一并保全。独立 anchor SQLite 的 sequence/dirty/聚合摘要、跨进程 OS lease 拒同账号双启动；动作前持久 dirty，完成后 SHA 封存，崩溃/旧副本/未知效果拒开，保留已处理 ID；在冷备封存中读取原 inbox digest 集（不读原话），拒旧 done/expired 重投，即使旧队列年龄清理；新旧待处理不自动续发。
- FormalQQ 使用真正现有 QQTransport/QQGateway/QQInbox/QQConversation/ComponentQQDialogue 和同一 ComponentEvidenceReply native runtime（只本地固定模型/可信 PC Bridge），无第二业务账本、无模型选择外发对象、默认关闭；显式 enable 需要本机模型已经就绪及有权普通通道。逐请求/secret读取、gateway连接、生成和发送都检查当前 owner 签权、有效期限、原来的旧 writer fence 和 #280 双域许可；撤权/private 阻断、/cloud 不付费（文本说明）、主动与媒体未启，不自动开始任何线程。已发/不明确不重新生成或发送。真实 live=True 硬拒：待独立认证 QQ checkpoint lane 与 #282 PCBridge/固定 egress/凭据入口接好，并另行取得机主授权。injected request/connect 仅可信测试调用者使用，fake 回环走实际协议；不是阻断任意恶意 Python 回调的网络沙箱。
- checkpoint_observation() 只产生干净已提交 pair/epoch/approval/sequence/digest，checkpoint_later 拒域错、倒退或同水位篡改；为 PC 持久化认证的 #280 双域 QQ 最高值下一阶段接口。当前独立本地 anchor 不能防整台云机器同时还原两目录；禁止用这种本地证明开启真实QQ。两端均恢复及已运行时未观测离线写的局限沿用本人双域选择，并在后续冷启证据不足时拒恢复。

## 验证与限制

- 最终 Windows、WSL 各16/16（18.606秒、6.946秒；#285 2项、#249 5项、#255 9项）：python -B -X utf8 -m unittest -q tests.test_web_component_formal_qq285 tests.test_web_component_persistent_qq249 tests.test_web_component_qq_auto_media255。实际 #280 合成签权和双端 mTLS、#281 合成旧库双冷备、原四账本同一 bytes、实际旧 done/expired ID 不重发、新文本经原 QQ gateway 帧和假 Tencent HTTP 唯一 msg_id 送达，真正固定回环假 Ollama 一次主答、native 同库写入；重启新 ID 防重、旧QQ云计数1/16保留、/cloud仅说明、不请求供应商。真实独立进程 lease 冲突、错误 owner/签名、dirty/旧 active restore、撤权、真 live 拒、摘要 seq 退回/同 seq 改摘要拒。
- 未进行实际账号、服务、正文、Key、QQ 发送、PC Bridge 真机音频、收费、SSH或停旧服务。合成回环只验证协议。尚无可信 PC 持久 QQ checkpoint 远端签权与 #282 正式云桥接入口；用户同意同时回退局限不是单节点可用本地证据替代远端。整仓由主控合验。

## 断点与下一步

- #285 稳定，交主控。接手下一阶段先用独立固定双证书+既有 #280 signer 的认证 lane 实现 PC 持久 QQ 最高水位及 cold fresh 确认，仍只合成，不得将本地 checkpoint 回退拒绝宣称为跨物理域验证。正式 live 启用需 owner/QQ 权威与 #282 首选实际 PC 模型和受限 egress 一并核验，另获本人批准。

- 后续 #289 已实现独立 PC QQ 最高水位及 live 可信门禁接线，见 [#289 交接](2026-12-24-289-dual-qq-checkpoint.md)。此处记载 #285 初始硬拒的历史阶段；当前实际部署/签权、真实账号仍未开启。
