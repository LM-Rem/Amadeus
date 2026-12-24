# 2026-12-24 · Web 与 QQ 共用唯一正式电脑节点 #293

状态：已完成

## 任务与基线

#292 已独立冻结为 `e77090e582bda0027d2dd501eb8c9271d0568d495317274a5201f45103c378e7`；本轮只在其后工作区继续。解决 #290 正式 QQ 与 #286 Web 争用同一个原 PCBridge 的问题。#294 另负责 QQ 媒体与主动跟进。不触碰实际 ECS、QQ/AppSecret、模型/真实历史或付费。

## 改动与决定

- `amadeus/web_component_shared_pc293.py`：`WebApproval` 必须从独立固定管理员根核验 #286 Web mount 与 QQ mount 引用的**同一份**签名 PC grant（同 owner、pair/epoch/worker/model/weight/bearer），分别判定两条业务权。显式组合仍禁付费配置。全新 `SharedQQWebMount` 沿用同一个 #290 ComponentVoiceHub、exact ComponentBridgeModel、原生 ComponentEvidenceReply 和授权 session；不是另造第二套问答框架。
- `run-internal-web-qq`（两端）与 #282 正式 app entry：普通 Web 页面复用登录、CSRF、普通文字及已签明确 voice 的来源绑定原生 PCM 语音，QQ 按自己独立 owner/app 和四旧账本许可送文字。同一 PC worker 单盘口。PC 端仍是原独立 QQ checkpoint mTLS，不需 QQ secret。旧 `run-internal`、`run-internal-web-routes`、`run-internal-qq` 不推导新授权。
- Web 撤权取消仅属于 browser session 的待答事件、读回句柄和 speech，不清 QQ inbox 或共享 native runtime；QQ 撤权设置独立 stop，并在仍有效的 Web worker 领取任务前取消自己的活跃推理 Event，禁止借 Web bearer 领取已撤未领 QQ 作业。两条都撤/公共 PC grant 撤则 worker 拒。没有自动续签、重试疑似已发消息或付费 fallback。
- `pc_online()` 返回 true（当轮固定 worker/digest）、false（经认证的明确关闭包）或 None（未知/超时/不符），供 #294 的独立媒体/主动权使用。仅 Web 明示 voice 时过滤保留这一声线，QQ 默认仍无媒体/主动权限。
- [双端共用电脑节点入口](../双端共用电脑节点入口.md) 记录正式签批/已准备槽/实际启动顺序及撤回。

## 验证与限制

- 重用真实 #281 合成冷备、独立证书与 owner Ed25519 签名、真实 #285 账本、#289 PC mTLS checkpoint。测试代码 `tests/test_web_component_shared_pc293.py`，两方向真 HTTPS：同一 worker 接受 QQ 文字、普通 Web 发问及来源绑定 Web WAV。撤独立 Web 文件时 QQ 仍可用；撤 QQ 文件时 Web 仍能完成文字/语音；两者撤后 worker 拒。
- Windows 2/2（116.652s）、WSL 2/2（12.237s）实测完成。随后针对撤权发生在 QQ 未领取作业的竞态补更严测试：WSL 已验实际排队作业不再领出、fake HTTP 不出现第二条、Web 同一 worker 仍成功。独立 #290 兼容回归与该次收尾另由主控汇总。
- 所有运行中的模型回复、语音 WAV 和 Tencent 返回均为确定性合成；不访问实际模型、官方QQ或付费服务。Windows 管理员根采用明确替身，不宣称真实 Windows/ECS 部署或用户正式验收。并行 Windows 测试时间波动明显，不用本次测试延迟代表真实 ECS 性能。

## 断点与下一步

#293 已消除正常 Web 的本机语音与 QQ 文字入口二选一。QQ 自主消息、语音/表情贴纸、模型自动媒体以及旧云端预算 fallback 要另获功能专签并接 #294 实现；本轮没有把 Web voice 授权误用为 QQ 媒体权限。正式迁移、真正设备服务账号与网络路径的检查、现场签批和取证仍须机主安排。保留当前线上服务与上一候选版本，不自动切流量。

