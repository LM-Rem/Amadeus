# 2026-12-23 · QQ 正式文字通道 #172

状态：已完成

## 任务与基线

- Dot，feat/plan-history，HEAD b8738aa；接续 [#171](2026-12-23-171-qq-ecs-pair.md)，保留所有未提交改动。
- 用户明确批准 #149→#170 正式切换、短停冷备、保持既有 AMF1 配对；仅本人 QQ 文字，电脑本地模型，不许付费、语音或主动消息。

## 改动与决定

- 代码槽与 QQ 依赖已独立准备，新增覆盖层只增 QQ 必需出站、私有状态写路径，不新增公网入口，不回滚业务库。

- 电脑断线时正式事务未启动；重连后核对原 #149 和 QQ disabled，再走完整事务。冷备 `/var/backups/amadeus-qq170.eg_9ealc` root:root 0700；日用 7 文件/4 SQLite、QQ 3 文件/3 SQLite，逐文件 SHA、integrity_check 均通过，原凭据不复制。旧 #149 套件及 mTLS 绑定仍保留；不恢复旧业务备份。#170 冻结 ZIP 未修改。
- 新 systemd 覆盖 `50-qq170.conf`、同进程 `launch170-paired-qq.py`，既有私域与 Web 沿用；新增 QQ 状态写权限及四个 QQ 官方 DNS 实查的 IPv4 /32 出站，不开新入口。初次 QQ 长连接失败定位为原模型服务 NSS 仅 files、hosts 精确内容授权；试加 QQ hosts 被原 `daily_provider_profile_not_authorized` 正确拒绝，立即恢复原 Web。不得取消/放宽该授权门禁。
- 新部署专用 `deploy/product170/qq_pinned_egress.py`（SHA-256 6358e127c2b912e9bebfa5c87f16f53d26cc706103e0e7e280c8ee7d551f914c）、`tests/test_qq_pinned_egress170.py`：根账户固定的 QQ hostname→数字地址映射只在 QQ 请求内使用，原 `/etc/hosts`、NSS、模型 IP 完全不变，TLS 系统 CA/SNI 仍严格验证官方主机，WSS 既有认证和心跳继承不变；没有 DNS 全局补丁、不连接任意主机、不在发送后重复 POST。映射存于专用 root 文件 `hosts170`，**未挂载为 `/etc/hosts`**。删除曾为诊断添加的 DNS stub egress。若 QQ 官方 IP 改变，失败关闭，后续需重新审查映射。
- 真实 QQ 首次 READY 后 edge 因后端 stop 的依赖关闭，事务自动关闭 QQ 恢复 Web；最终修正先 start backend 再 start edge，等待双方就绪。最终同时真实 READY、网页 200。无 API 请求/真实 QQ 消息发送；当前用户只授权本人本地模型文字，语音、主动消息、云付费及表情映射未启用。

## 验证与限制

- 已核对双服务 active、原三个监听端口 18443/18779/19855 不变、TLS 首页与 CSS/JS 200、匿名 session 401、QQ 公网路由 404。ECS 原门禁下新直连适配器未认证官方 GET 401、未批准的网关拒绝；真实 QQ READY 与 ESTAB 到官方 443，进程 RSS cgroup 约 28 MB，QQ enabled true、voice/proactive/proactiveAI/cloud false、cloudQuota null、inbox 空。Win/WSL 新增固定出站回归各 3/3，文档 577/66，历史整仓 1451 项零失败本轮未重复。18:37 用户确认 QQ 文字对话出现在云端网页；服务器只读聚合 double-check：inbox done 2、发送回执非空 2，dialogue done 2，cloud false、cloudQuota null，双服务 active。正式文字收发和同库普通记忆初验通过；长稳与媒体未验。

## 断点与下一步

- 正式 #170+部署适配器运行，文字收发真实验收通过。下一步等待本人批准语音（现有 PC TTS，仅显式 /voice），再单独验主动消息。禁付费、语音、主动消息。在后续正式候选固化适配器、增加连接健康与安全 IP 轮换，不主动改 DNS 或退回旧数据。
