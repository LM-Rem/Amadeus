# 2026-12-24 · 分量持久宿主 mTLS 双端控制面 #260

状态：已完成

## 任务与基线

feat/plan-history，cb2dc4a；读 AGENTS、#224/#245/#258 既有交接，保留他人未提交源码及 #257 冻结包。此前真实独立持久宿主与真实 mTLS 已单测，尚需同一持久 store 同时供日用 HTTPS 与分量同步使用。仅独立新模块；不启用真实 PC/ECS、真实源、SSH 或付费。

## 改动与决定

- `web_component_synced_host.py` 与合成交接启动器新增独立控制面。固定回环、明示双方证书及 SHA-256 pin（与浏览器 Web TLS 证书分离）、pair/node/peer 以及现存独立回执路径。预检只读 schema、marker、相同 native/floor 元数据、外见证/intent、持久 receipt；生成含确切文件身份/路径、批准范围、证书、水位的计划摘要。在已有 #245 OS 独占租约下重新核对计划后才启动同一持久 `WitnessBoundStore` / `Daily` 与 #224 `ComponentLink`；两服务监听前完成见证/receipt/配对校验，绝不自动创建库或回执。回执对端已确认序号高于现有本地 head 是启动拒绝；失去运行时本地独立回执或服务租约同样拒绝普通写入和读取，区别于网络断开。
- PC 可信控制端明确单次或有界追齐，默认不自动联网，仅可信配置允许0.5–60秒定时轮询；可暂停/继续，网络不可达保留本机记录、无需重建库，不重发任何非固定身份或协议的请求。pin/peer/protocol/回退拒绝阻断后续直到新可信复检及重启，暂停/恢复不能绕过。实际回环 TLS 返回后仍需成功对端确认；新控制器要求连续两次相同且完整的本地追齐水位，才能确认云已收到末次接收确认。状态表示最近交换的证明，不宣称当前物理网络在线。
- 新 `FixtureApproval` 仅允许 marker synthetic-fixture 和精确计划摘要、purpose synthetic-persistent-sync-only；`prepare_fixture` / `synced_fixture_host` 的非合成模式始终拒绝。#258 分次审批清单不是权限对象，#247 simulated token 也不能激活真实服务。本候选未改 #257 冻结分支的源码和包。真正的第三见证仍需要独立物理故障域、正式网路与切换授权。

## 验证与限制

- Windows/WSL 各16/16（#260新5项、#224四项、#245七项），Windows74.773s / WSL52.156s：`python -B -X utf8 -m unittest tests.test_web_component_synced260 tests.test_web_component_transport224 tests.test_web_component_persistent245 -q`。
- 真独立 Windows / WSL 子进程分别模拟 cloud 与 pc，真实 HTTPS 日用写入、真实 pinned mTLS 双向增量，日程跨端原定/当前、普通聊天互见、私密隔离；暂停期间两端分别写且不自动同步，明确恢复。初验发现实际单次回复 PC本地追齐但云未收到最后确认，修改后验证 `ONCE` PC local_watermarks_equal=true 且 settled=false，云也未 settled；继续相同完整水位下真实第二次交换才两端 settled。
- 真实关闭云进程（连接拒绝），PC 正常保存新普通记录，明确审批新同回环端口配置并冷重启两端，旧回执水位继续、同步离线记录。云撤回日程后两端原日程与依赖答复不复活，而独立原用户请求保留，再冷重启仍有效。错误 pin 在真实 TLS 中拒绝且不向云披露当前内容、本机正常使用，不能用暂停/恢复绕过 blocked；计划元数据不写文件、过期计划/非合成标志拒；实际运行中本机 receipt 文件暂缺拒普通读写，旧本机+floor 合成备份低于对端 ack/独立见证拒开；受信启用定时轮询的真实跨进程暂停/恢复实测通过。
- [分量日用持久双节点同步演练](../分量持久双节点同步演练.md)。这是同机真实两进程和共同独立目录 witness，非生产真实多机故障域、ECS、SSH、物理跨端网络、第三方传输或真实迁移验证；没有访问用户实际数据、真实模型、付费、外部通信或部署。大库两端长期并发与真实网络故障恢复延迟尚需验收。

## 断点与下一步

#260 独立代码、交接和双平台验证均完成。主控汇总，下轮才考虑正式可信宿主统一启动配置与 F2/F3 实际授权接口。当前明确不支持用 synthetic plan/token 或实际命令草稿启动生产服务；真实 endpoint 传输、真正第三故障域、跨设备回执恢复、未决撤回/ingress 见证精确同批次恢复仍需后续真实批准及设计，不删除既有 pending 标记。