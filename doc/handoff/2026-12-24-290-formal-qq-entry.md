# 2026-12-24 · 正式 QQ 专用接线 #290

状态：已完成

## 任务与基线

在 #282 正式入口、#285 原 QQ 四账本、#286 独立 PCBridge 签权、#289 双端 QQ 检查点上做真实控制流装配。保留已冻结 #284 候选 `27445d142476197250d1a1282f33f85706410908861f12f74a0dd63a24e90ccf`，待其完成冻结后才改当前 #282 源。仅合成批准、账本及替身供应商；未读取实际生产历史或凭据，未部署、停服务、连模型、调用 QQ 或付费 API。

## 改动与决定

- 新增 `amadeus/web_component_operator_qq290.py`：固定管理员安装根，只在明确命令进入。精确核验原文件字节、QQ live owner grant、同账号/AppID、既有独立 PC route owner grant、模型与固定 worker/bearer/digest 匹配；每次 QQ 外发/worker 接入复核有效性。撤下/改动文件即停，不自行重签或创建账户。
- `provision-qq` 仅在 #280 两端可用后分别首次初始化：PC 独立保留与 floor，cloud 使用 #285 复制四旧账本；不发送，已有文件拒绝重建。
- `run-internal-qq` 在 #282 同一进程及已授权 native store 上：PC 独立签名/固定 mTLS 检查点（无 QQ 凭据或外呼），cloud 原 PCBridge bearer 端点加签名的 worker/权重白名单、同 ordinary 运行体的 ComponentBridgeModel、真实 #289 `mount(live=True,...)` 装配与原网关线程生命周期。等待实际 worker 权重、PC 检查点确认后才 enable/serve；正式配置使用原固定官方外呼实现。失败仅有限地重试尚未开始的 peer 连接；开始授权/潜在投递之后不自动再开一批。普通 `run-internal` 与 `run-internal-web-routes` 不扫描、不挂载 QQ。
- `tools/component_qq_grant290.py` 提供独立离线 inspect/sign；与既有 owner 签发和完整 QQ grant 规则一致。具体机主操作见 [双端正式QQ文字入口](../双端正式QQ文字入口.md)；安装根、Linux 服务身份及停写步骤沿用 #282/#283，不降低现有安全门槛。

## 验证与限制

- Windows 与 WSL **各 1/1** 专项：`python -B -X utf8 -m unittest tests.test_web_component_operator_qq290 -v`。使用临时固定根替身、真实 Owner Ed25519 授权、实际 #281 cold 文件、真实新 QQ 四账本与 PC 双 retained、PC 检查点 HTTPS/mTLS、同 #282 日用 HTTPS 内的原 bridge worker 端点。错 bearer 被拒，真实固定模型 job 只入队一次，用合成日本语/中文答案完成后，实际 QQ 协议在本机 FakeHTTP 收到一条消息。真实外呼工厂被明确替换，不连接腾讯；原始 gateway 长连接行为已在 #285 单独验证。本测试以受控 serve 回调替代实际网关线程接收，不宣称真实 WebSocket、ECS、DNS 或管理员根验收。
- 未许可普通 Web 的 bridge 模式仍不能调用此专用 QQ 模型；移除已审文件使授权失效。现有 QQ 账本只读原件不变，使用另外四份私有候选；PC 端不需要 QQ secret。
- 真实设备尚未安装；新流程上真实账号需要机主重新核对当前允许权限和现场身份，当前生产版本未改动。

## 断点与下一步

目前实现的是正式 **文字 QQ** 专模式，不代表恢复旧项目全部QQ功能：主动消息、自动/手动语音、表情包、付费 fallback 仍关闭；Web 远端日用桥与 QQ 不能同时竞争同一个原 worker（当前需选择显式独立挂载模式）。下一步应合并唯一 worker/hub，在同 native runtime 内保持独立的 Web 登录/CSRF 会话权与 QQ owner 签批，Web 注销只撤自己的会话，QQ revoke 只撤 QQ 权，二者不互删仍获准的业务。正式阶段遵循停写迁移、真实共享设备验收及重新授权；不能用本次合成结果宣称生产已通。

