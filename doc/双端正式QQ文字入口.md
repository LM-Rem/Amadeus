# 双端正式 QQ 文字入口（#290）

本页给出在**已完成且获批的新 s5 普通运行槽上**单独恢复个人 QQ 文字的流程。不是当前旧 QQ 服务的更新脚本。不要现在执行，因为本轮只是代码和隔离验收。默认 `run-internal` 和 `run-internal-web-routes` **不会读取 QQ 文件**。

## 所需独立批准

必须有 #280 正式 enrollment 与有效 boot-grant；#281 真实两端停止写入、验证四个 QQ 原账本及全部旧源，#282/#283 通过旧写者隔离，#288 已建立新的独立普通槽。仍应确认原 QQ 网关与所有旧主动任务都停写，不将其配置为双在线。QQ 机主、AppID、历史已回复/不确定发送、seen/预算等旧账本保持原状态。全程无自动创建新账号。

另外需要**两份 owner 专签**：

- #289 的 live QQ grant，精确绑定 QQ 账号、AppID、原四账本 SHA、首次独立批准编号、双端 pair/epoch、旧冷备、PC 检查点路径，以及固定外部通道配置。
- #286 的已签 PC compute 授权：作用域 `ordinary-web-to-owner-pc`，唯一可信原 worker、已安装常驻模型权重摘要、固定 bearer 摘要、同一机主/双端/epoch。#290 仅以它限制确切的 PC worker 及模型，不把 Web 浏览器会话当 QQ 授权。两份专签的模型名称必须完全一致。

不将真实 AppSecret、API Key 或 worker bearer 写进聊天或源码。QQ grant 不是付费权，也不允许主动消息、媒体或历史自动重发。

## 1. 离线准备签名

- 在受信签发端准备两个 JSON。cloud 的 `qq-live-spec-290.json` 精确形状：
  - `credentials_dir`：已授权且私有的原 QQ 配置/凭据目录；应含现存 `qq-config.json`、`qq-app-secret`，对应原拥有者及 AppID。仅部署时在实际 ECS 上核对，不复制给签发工具。
  - `network_pins`：现有 QQ 固定外呼组件认可的官方主机及经机主核对的 IPv4 地址集合；不接受任意主机或私网。
  - `peer_port`：该专用 PC 检查点访问口（loopback 隧道），与浏览器、原生 sync、互证 listener 不同。
  - `peer_lane`：字段 `ca,cert,key,peer_sha256`，必须符合 #280 对 PC 同伴 lane 的 enrollment；只指本机受保护证书路径。
- PC 的新、互相独立、受保护 checkpoint 文件与 floor 绝对路径也单独核对。QQ grant 的 `live_config_sha256` 为 `amadeus.web_component_formal_activation.digest(live_spec)`，`pc_retention_sha256` 为同函数对 `{"path": "<新PC留存文件>", "floor": "<新PC独立floor>" }` 的规范化摘要。真实 payload 其余字段见 [#289](handoff/2026-12-24-289-dual-qq-checkpoint.md)（`amadeus.web_component_formal_qq._payload` 是完整合同）；必须 `route="pc-bridge"`，不得选任何云付费模型。
- 受信离线端运行 `python -B -m tools.component_qq_grant290 inspect --proposal <QQ提案> --root-public <公钥> --root-pin <独立指纹> --enrollment <已签文件> --boot-grant <已签文件> --openssl <绝对路径> --openssl-sha256 <已核对摘要>`，只打印待签作用域和精确摘要。审阅后使用相同参数换为 `sign` 加 `--owner-directory <离线owner加密身份目录> --confirm-sha256 <已审摘要> --out-new <新签名文件>`，由 owner 私下输入签名口令。没有任何网络调用，没有自动续期。
- 使用既有 `tools/component_routes_grant286.py` 独立签发 PC compute route；不能给 QQ grant 自行选择 bearer、改权重或忽略 PC 固定同伴。

## 2. 配置两个节点的独立 mount

固定管理员控制目录沿用 #282（Windows `C:\Program Files\Amadeus-Control282`，Linux `/etc/amadeus-control282`）。按站点已有分权规则放置管理员控制但服务仅可读的公开 JSON。下面的摘要为包内文件**原始字节 SHA-256**，区别于 owner 规范化提案摘要。两台均装完全相同的已签 `qq-owner-grant-290.json`。不得从 HTTP 下载动态授权，不写环境变量或运行时生成新权限。

两节点各自安装 `qq-mount-290.json`，严格含以下字段：
- `format` = `amadeus-operator-qq-mount-290-v1`。
- `node` = `pc` 或 `cloud`。
- `qq_grant_sha256` = 当前已核对签名文件 SHA。
- cloud：`live_spec_sha256` = 上一步 live spec 文件 SHA；`pc_grant_sha256` = `web-pc-grant-286.json` 文件 SHA；`pc_retention` = null。
- PC：上述两个摘要为 null；`pc_retention` 对象为 `{"path":"<全新保留文件>","floor":"<独立floor>","port":<PC固定检查点监听口>,"lane":{"ca":"<PC服务CA>","cert":"<PC服务证书>","key":"<PC服务私钥路径>","peer_sha256":"<cloud客户端证书指纹>"}}`。保留路径摘要必须与签名完全一致，两个本地容器不重叠且不是普通状态/见证目录。真实端口按 #280 两端通道核验，使用独立 loopback 隧道，不开放公网。

## 3. 明示准备，再进入 QQ 模式

沿用 [双端内部日用入口与信任安装](双端内部日用入口与信任安装.md) 的固定启动程序、安装根、Windows DPAPI 与 Linux systemd Credential。禁止以 root 身份运行服务，必须先通过 #283 的服务 UID/GID、私有退休原件与最小权限要求。

1. 让其中一端保持正常已签的 `run-internal`，另一端同样按其正式服务身份及对应凭据显式执行 `python -I -S -B <固定启动器> provision-qq`。PC 初次独立写 QQ retained+floor；cloud 初次从双端已验冷备复制**四份完整**原账本并生成独立 checkpoint。该命令不会连 QQ。两端分别准备；重复命令拒绝已有目录/文件，不可用删除重建消除拒绝。Linux 需要通过同一受信服务单元的加密凭据，不能直接把节点口令放在命令行。
2. 在旧 QQ 确已关闭并获明确 channel 切换许可后，两台使用 `run-internal-qq` 替代普通模式。PC 只运行额外受 pin 保护的 mTLS QQ 检查点监听（不持 QQ 凭据、不接群消息）；cloud 使用同一新普通存储/见证/日用服务器，挂原 PCBridge worker 端点。此模式目前只恢复 QQ 文字，保留日程、记忆核对与 PC 从本机往日用对话；不同时启云 Web 的另一套已签 PCBridge UI 挂载。
3. 原 PCBridge 必须按已经审定的私有访问路径、同一 worker bearer、同一 resident 模型权重连接 `/api/live/pc-bridge/exchange`。不使用浏览器 cookie/CSRF 当 worker 认证，不开放额外猜密码入口，不下载或加载模型。日志 `awaiting_signed_pc_worker` 只表示等待；`text_authorized` 说明已经核对 PCBridge 模型、独立 QQ 检查点及原身份、获准进入原网关，**不是已确认消息送达**。
4. 正式首次少量真实 QQ 文字交互需要机主明确批准并亲自确认收件；验证旧消息去重、同一新 ordinary store、错账号/错凭据拒绝、PC 重启与退出。退出或撤下已审授权使后续外发失效；不能靠重签旧水位通过拒绝。真正 provider 或公网故障只能修复后单独复验，不自动重复可能已送达的消息。

## 当前边界

- 默认模式不扫 QQ 安装，主动/自动表情包/语音/云 API fallback、旧计费策略的对外调用仍关闭。尚未完成 Web 与 QQ 同时共用单一 PCBridge 的双 scope 组装：需要单 worker hub、独立的 Web 登录会话和 QQ owner lane，不能用两个互相抢任务的 hub；Web 注销不能撤销独立已签 QQ，反之亦然。
- 本轮只以合成签名、临时两套状态、实际内部 HTTPS/固定 worker job、实际 PC mTLS 检查点和本机模拟 Tencent HTTP 证明产品接线；未实际装入管理员根、部署 ECS、运行真实 PC 推理、发送真实 QQ 或触碰付费服务。

