# 2026-12-24 · 双端身份不变的前向续签 #320

状态：已完成

## 任务与基线

- feat/plan-history cb2dc4a，承接 #280/#282/#289、#315–#319 单一离线恢复口令。用户希望日用登录口令+独立恢复口令，原逻辑身份和密钥权限不变。本轮仅核心 native ledger/独立 floor 前向续签、独立离线签批工具及合成安全验收；**正式固定 launcher 未接 capture/apply，QQ 和其他可选渠道的续签/账本迁接尚未完成**，不标为完整成品续签。
- 原 profile binding 包含 enrollment + boot-grant，不能用重新 provision 或空库、降水位、复制旧文件替代续签。不修改他人共享代码，不读取实际设备、生产记录、密钥、模型、SSH 或付费。

## 改动与决定

- [核心续签模块](../../amadeus/web_component_formal_renewal320.py)：同一安装 root、owner、PC/cloud 节点公钥、域 UUID、pair/epoch 完全不变，旧 profile 可在其原签名有效窗口仅作历史验签，不得运行过期许可。新 root/owner 签名、新有效时窗、新 approval，必须轮换证书 pin 或延长期限。两端原日用停止、原退休 writer fence 可信回调、实际同一 OS service lease 下，签发同一 request UUID 的 cold receipts（原生水位/撤回集合摘要、原对端保留水位/序号、实际本机原文件位置和身份摘要）。签名仅绑定收据摘要，使用原 Node signer，不传原历史正文。
- 双端收据独立身份验签，最多 24 小时，双方 current native 要完全已同步，且各自原 retained 不可领先于对端最新 native，禁止回退；新 enrollment.initial 须精确为双方此次 cold snapshots。复用原 owner 恢复密钥明确审核并签独立前向记录，绑定 old/new profile、两收据和新审批 ID。
- 原位续迁只修改原 peer ledger 与独立 floor 的同一附加 SQLite 事务，原文件 inode、native DB/floor、外部 witness、事件不改；旧对端保留水位增至刚确认的对端新高水位、原 sequence+1，绝不从 0 重新建立。拒绝缺失、错误 schema、热 sidecar、两份 ledger 不匹配、fence/lease 失效、原位置或 native revision/撤回变化、签名篡改。原位提交后由真实现有 FormalPeerLedger.open(new) 复核。完全同一签批和原生状态重复调用为 no-op；一侧迁完另一侧未迁普通 cold gate 仍封闭，不能恢复旧 binding。
- [离线审核签批工具](../../tools/component_forward_renewal320.py) inspect/sign，不打开 DB。审核显示旧/新时窗、TLS 变化，两个节点源水位/撤回数量和原/拟序号。sign 复用 #315 open_control 仅解锁已登记 owner，用现有隐藏输入的独立恢复口令，签署确认的精确摘要；无新的人类口令。库 API 可在同一已审核的离线恢复会话接原 owner signer。
- [同身份双端前向续签](../同身份双端前向续签.md) 具体步骤与限制：真实固定 launcher 必须后续接现有 HeldLegacy、LegacyPathFence、旧/新配置与 evidence 校验和实际冷停/启动流程。本轮不提供任意路径生产写入 CLI，也没有实际升降级。旧过期且双端未同步不能强制续签或放宽证书校验，需另行安全离线合并；部分迁移后出现变化/许可过期/断电 torn 两份不一致要封闭人工复核，而非用旧副本覆盖。
- 原 QQ 云 checkpoint 与 PC retention 明确直接依赖旧 QQ grant digest、approval；必须另建正式双端前向重绑，原四个 active ledger、owner/app/processed IDs/未确认回执、日16额度全部保留，不重 provision/清空；本轮未实现。WebTextLedger 若 scope/pair/owner/route 完全相同则其既有预算 binding 独立于 boot grant，但仍需新独立付费签权与账本实际核验，不能自动恢复。其他 Web/QQ media/PC 记忆/语义/Live2D/感知等需逐项新签原授权，不从本轮 native 续签推导。换机/identity 改变、pair/epoch 改变不支持；原双域局限不变。

## 验证与限制

- [#320 专项](../../tests/test_web_component_formal_renewal320.py)：Windows 最终专项 2/2（53.566s），WSL 最终与原 #280 联合 9/9（2.311s）；后追加两个有效签名负例（任一原 retained 高于当前 peer，以及已签 native 未同步）WSL 2/2（1.328s）通过，Windows追加主专项1/1（52.670s）通过。原 #280 Windows 七项全通过。所有仅为临时合成旧、新加密节点公钥/证书及真正回环 mTLS，旧 boot-grant 设置为已过期、历史签名仍可核验；并非真实过期部署。
- 合成双方先普通写入及撤回其中旧 turn，然后导出原签名收据；以新 pin/新 owner 批准原位前向更新两个 ledger/floor，先 PC 完成时 ordinary cold gate 仍封闭，原旧 profile 不能访问新账本，精确重试无写入。云亦迁完，native data/floor/witness 字节摘要与续签前完全相同，新 mTLS 互证后仍见正确原文且旧撤回未复活、可再写新普通事件；旧 pin、错误 config/evidence、源/角色/epoch 错、篡改签名、未同步及保留更高水位、旧初始状态、busy lease、失效 fence、torn floor、缺失文件、旧收据后续新写均拒绝，无空库创建。签批 CLI 实测使用同一假恢复口令读取原合成 #315 控制 marker 并实际加密密钥签名；Windows ACL 校验只为该临时 fixture mock，WSL 实际 Unix 文件权限验证。这不是正式 Windows ACL、真实 ECS、证书轮换或 QQ 日用验收。
- 早期测试 fixture 与旧 native 模式权限和 Windows 测试连接关闭冲突仅属测试问题，已修复测试，不放宽源路径/权限。失败测试自己的残留合成目录已确认绝对 TEMP 范围后清理，无实际数据操作。文档检查最近 765 份文档/66 决策，链接/JSON 正常。

## 断点与下一步

- #320 核心源码稳定，交主控统一更新交接索引及冻结。未提交或推送。无真实数据/密钥/服务变更；所有测试进程均已结束，无本轮遗留后台进程。
- 真正可日用且简单续签前需完成真实可信入口、冷停确认与两端前向恢复、原 QQ checkpoint+PC retention 的合成验证与迁接、所有原可选 grant 的重新审核，在独立机主许可后才进行实际操作。