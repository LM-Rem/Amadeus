# AMF1 → s5 正式迁移运行清单（命令草稿，未授权执行）

**当前不应停写或迁移。** [#256 双端只读预检](handoff/2026-12-24-256-amf1-metadata-live-preflight.md) 的真实历史样本只证明 PC40/ECS52 事件、PC head2/received38、ECS head50/received2、云尚有12条待确认，QQ当日云文字1/16、主动0/16，当时无未决队列；这不是同步后水位，更不是冷备或停写证明。容量在旧上限内但尚未达到转换条件。现网保持 #189、PC #162/r2，不使用或恢复旧快照，不启动新服务，不增加任何付费额度、API请求或真实QQ消息。

## 一、明确许可的顺序

每一步由本人单独明确批准其实际范围，受信操作员核实后才可行动。本清单、任何 JSON 审批草稿、已获批准的元数据预检、合成测试的批准 UUID 或 #247 的 synthetic COMMIT **均不是真实运行许可**。工具不验证会话身份、不执行命令；命令是供受信操作员分项核对的模板，不是可直接粘贴整块运行的脚本。

| 顺序 | 许可范围 | 完成后必须具备的证据 |
|---|---|---|
| 1 align_sync | 只通过已有双节点评配对同步未确认事件；这是写入，不属于前次只读预检 | 两个新采样的 #210 元数据，双方本地 head/confirmed/对方 received/对方账本 remote/in_floor 等完全一致；无隔离/不稳定/日志旁文件，双方 52 或更新的全量不能只截取 12 条。 |
| 2 freeze_old | 维护时间、暂停所有旧入口/算力/QQ/外发并等待在途安全结束，关闭后重采样 | 两端均旧写者停止，原日用/边缘/独立PC、受限同步端口、Bridge、所有实际 QQ writer 和其余旧 writer 均已核实；最终确认水位和对齐样本完全同一。任何新增事件或不明动作，一律停在维护，不能以“看起来差不多”为由做冷备。 |
| 3 cold_backup | 真实机主私有冷备位置、文件范围、谁能读、是否允许跨机传给受信隔离工具；旧数据库及QQ原账本各自完整保存 | 原件/副本每个 SHA256 相等、无日志旁文件、普通单链接、ACL/模式与 SQLite 完整性检查。一致未变水位、QQ全部 de-dup/预算/授权凭据安全处置；独立操作员按 #252 预先写实际批准清单。 |
| 4 inspect_shadow | 只在这两份已停写/批准的隔离冷备中逐项核对业务明文和旧源依赖，输出聚合分类；不读取运行中活库 | #252 全量精确事件等价、原身份/互配/全部源索引、墓碑和撤回证明；分类报告给出合格独立普通用户原话、旧未知/依赖失效/阻断数量，未选择/迁入旧助手。 |
| 5 select_policy | 本人明确决定旧用户原话迁入政策；无须逐条回复，但不默认全部 | none / explicit / all_eligible 三种策略、确切排除/选入 op、与刚核实的分类证据绑定；旧助手 0 入模型，生成受保护的精确选举文件和摘要。 |
| 6 convert_shadow | 在两个新隔离绝对目录建立 s5 影子（不得上线） | #252 完整转换报告、原定/现定/墓碑、选举/源摘要及目标精确事件等价；父级 INSPECTION_ONLY 始终保留。 |
| 7 prepare_isolated | 新云/PC 隔离检查及成本/见证策略；不开放真实渠道 | F2 必备真实双端独立认证、见证、专用启动控制面、现有绑定和附属状态，仍无真实运行批准。 |
| 8 F3 与分渠道恢复 | **尚未实现真实生产协调器，不得执行**；未来须同一真实 cutover ID、双方可信共识并另批正式上线与恢复各通道 | 真实旧入口持久禁写、两端经已认证 F3 及单调见证确认，先内部无外发验收，再逐项明确批准 Web / PC / QQ / 主动 / 已授权 API。 |

严禁把“冷备保留”解释成“现在能从新日用或后台查看旧聊天”。目前新 s5 页面没有旧史自动浏览器，旧助手缺精确依赖的答复只能受限封存审核，零进入模型/主动回忆/反思。后续如本人需要，另开发带新撤回见证的旧档只读审阅；来源未知遇撤回必须保守失效、不能复活。历史选择策略仅针对符合 #252 规则的普通用户原话，不对旧语义真实性或隐私敏感性作自动保证。

## 二、现行路径和命令范围

仅从已核实 #256、#162、#163、#190 记录确定：Windows用户专用 "%USERPROFILE%\AppData\Local\Amadeus-PC-Production149\state"（工具沙盒的 LOCALAPPDATA 不一定相同）、已知项目 Amadeus-PC-Synced.cmd #162/r2、Amadeus-PC-Bridge.cmd；ECS 主库 /var/lib/amadeus-daily79/cloud.db 和 .sync.sqlite3，QQ /var/lib/amadeus-qq171 四个固定 SQLite，日用 amadeus-daily79.service，边缘 amadeus-ip-edge.service。当前实际独立 QQ unit 未查证，绝不猜测并停止其他服务。原配对 SSH 为只转发受限身份，正式运维会话独立。计划不含真实主机地址或凭据。

- 对齐只使用既有正常配对/自动同步。若旧 PC 副本正在运行，先等待其正常同步；若已正常退出，获第1步许可后才可显式调用原 "Amadeus-PC-Synced.cmd --product 162 --sync-check"。此命令真实写双端账本，单端返回 synch 状态不能替代两端新采样。若仍不同水位，不应进入冻结。
- 冻结：原 PC 副本与 Bridge 在自身终端 Ctrl+C 并等待正常退出（仅关页面无效）；ECS 先核实专用 unit 后关闭公网边缘，再停日用后端。不要盲目 kill 所有 python/ssh，不修改网络、原口令、证书或配对。已知回环端口 8786/19855/18779 和公网边缘 18443 检查无监听，以及所有旧 writer 已核实停止。单看 systemctl inactive 并不能保证 QQ 返回已送达；如果存在额外独立 writer/未决状态或旧服务无法安全停写，一律停止后续。现有 qq_control165 disable/revoke 会改变旧队列、授权，不用于无损维护。
- 冷备只复制明确允许的四个旧业务/同步文件与 QQ 四个账本，原件不改；另保留旧角色、人格、配置、预算、截图/待发计划等必需附属清单（不输出或传送旧凭据/口令/会话，未知配置不猜）。新目录必须不存在且与活库隔离，禁止通配型递归复制和覆盖已有路径。ECS 0700/0600，Windows 继承经核查的账号专有 ACL；原件及副本摘要和完整性本地保管，不显示在普通聊天。若冷备和终端采样跨 UTC+8 日切而无法证明旧 QQ 历史额度等价，停止复核，不重建账本。
- QQ 沿用原已绑定本人、同一消息 ID、回执和全部按日记录。两个实际独立账本仍每日各16；不初始化、不撤销授权、不重复已确认或不明派送，不因重配、撤回或换日重新利用旧请求 ID。历史日程派生的旧主动候选禁止直接重算重发。原 QQ 实际已授权配置如何绑定新宿主，须在 F2 专门证明；本次既不复制密钥，也不发出消息。

## 三、离线干跑使用方法

新模块 "amadeus.web_component_migration_runbook" 只在显式命令下工作，plan 只读一个**独立聚合 JSON**，绝不自行发现电脑状态或连接 SSH、SQLite 活库、QQ、模型或供应商。用 #210 已获许可产生的两端聚合输出，包装为：

```json
{"format":"amadeus-amf1-cutover-dry-plan-v1","baseline":{"capture":"<unique UUID>","at_ms":1234567890000,"scope":"operator-metadata-only","cloud":{},"pc":{}},"reviews":[]}
```

cloud/pc 填完整 web_memory_preflight 聚合对象（cloud 同时有 QQ 四账本状态）；capture/time 是受信操作员记录的实际独立采样标识/时间，不要伪造真实观测。合成使用 scope=synthetic-only，始终不能放行生产。将 JSON 放账号私有独立路径后：

```text
python -B -X utf8 -m amadeus.web_component_migration_runbook plan --report <绝对聚合JSON文件> --acknowledge-dry-run
```

返回下一阶段、未确认数量、需要另批的 scope 和 required_review_digest。获用户当次真实明确批准后，受信操作员负责写入 {"scope":"align_sync","decision":"<本次批准唯一UUID>","for_digest":"<上次所需摘要>"} 等草稿记录，工具仍输出 actual_authorization_verified=false、production_cutover_allowed=false、executed_commands=0。错序、多余/重复审批、摘要不一致、重新提交旧样本、水位倒退或仍有未确认均拒绝。没有对应最新审批草稿时，commands=[]。具备草稿时只显示该阶段命令，绝不执行。没有真正权限认证，不能将任意 JSON 视为本人批准。

阶段结束后再添加相应新证据：
- aligned 与 baseline 相同捕获字段、全新采样 ID/时间且同水位；
- frozen 含新的聚合样本和 stopped 对象，pc_replica、pc_bridge、cloud_edge、cloud_daily、cloud_peer、all_qq_writers、all_other_old_writers、all_inflight_classified 必须由受信操作员逐项确认 true（工具只检查明示，不证明远端进程真的停止）；
- backup 含又一次 stopped snapshot、cold_approval 真实批准 UUID、manifests（cloud/pc 的 #252 预先批准清单文件摘要）、matched_files（cloud/business、cloud/sync、pc/business、pc/sync、qq/inbox、qq/dialogue、qq/proactive、qq/daily_cloud，每项 {source,copy} 两个相等的 SHA256），以及 private_backup_verified、ancillary_preserved、no_credential_export 明示 true。摘要不输出聊天，先确保源和副本真实匹配；计划器只核对提供值。
- classification、selection 分别填以下只针对已批准冷备的分类和选择工具聚合结果；conversion 填 #252 的 inspection-report.json 与 inspection-manifest.json 对象（report/manifest）。工具绑定冷备两端清单与摘要、同一来源 lineage、选择摘要和 0 旧助手；准备完毕后仍永久拒绝正式激活。

分类仅在第4项许可之后：

```text
python -B -X utf8 -m amadeus.web_component_migration_runbook classify --cloud-shadow <已批准云冷备绝对目录> --pc-shadow <已批准电脑冷备绝对目录> --approval <同一实际冷备批准UUID> --acknowledge-authorized-cold-shadow
```

输出合计、合格旧用户原话数、阻断和仅供审阅数、内容/冷备的证据摘要，不显示正文或具体操作 ID。第5项本人批准全部合格原话（或不迁入/选具体单条）后，在账号私有目录保存完整策略文件：

```json
{"format":"amadeus-amf1-offline-selection-policy-v1","approval":"<同一冷备批准UUID>","decision":"<另一次本人选择明确批准UUID>","proof_digest":"<classify证据摘要>","strategy":"all_eligible","included_user_ops":[],"excluded_user_ops":[]}
```

此次批准 all_eligible 已明确选择全部未撤回、无旧日程依赖的合格独立普通用户原话；若已知某个原文对应 op，可放 excluded_user_ops；explicit 则只列 included_user_ops；none 两数组为空。未核实/ineligible 的任何 op 拒绝整个选择。具体旧 op 的受限核对需要另批，当前不公开列出旧原话或自动启用旧助手。执行仅在该私有工作区：

```text
python -B -X utf8 -m amadeus.web_component_migration_runbook select --cloud-shadow <已批准云冷备绝对目录> --pc-shadow <已批准电脑冷备绝对目录> --policy-file <私有已批准策略绝对文件> --output <独立不存在的选举绝对文件> --acknowledge-authorized-cold-shadow
```

输出仅选中数量和摘要，新文件含严格 #252 Selection 真实 op UUID 数组、0600/账号专用权限，内容不会进入聊天。两份冷备必须与分类时完全相同，旧选择与冷备同一次授权/另一次选择审批。然后只在第6项许可下按 [#252](handoff/2026-12-24-252-amf1-offline-conversion.md) 使用该选举文件转换两份影子，两个目标路径不存在且独立。每端2048旧事件/单文件64MiB上限仍强制；不超限截取，不从活库读数据。

## 四、真实 F3、见证和恢复红线

当前 [#247](handoff/2026-12-24-247-component-cutover.md) 仅 synthetic-only，#245 可信持久回环宿主拒绝所有 INSPECTION_ONLY 祖先；实际部署仍缺专用 Win/ECS 启动控制面、现行公网 HTTPS 边缘与跨端 mTLS 新角色/身份接线、真实双端旧写者持久栅栏、正式双端认证 F0-F3 协调器，以及旧 QQ 绑定/四个去重日额度账本、其他既有附属状态和原费用授权安全复用。不得移除检查标记临时启动，不得拿 #247 token 或此计划更改 ExecStart/pc-config 直接上线，不重开原同步端覆盖新 s5。

见证的位置须本人选择：
- 最省钱、利用现有电脑+单台 ECS 的可实现目标是分别将只含最小身份/单调水位/撤回证明的见证放在各自业务普通备份之外，并做真实 mTLS 两端互证。这样可抵挡单节点回退、另一端最新见证健全时保守拒绝旧资料；两端同时被回滚、损失或不可达时不能证明最新，保持不可用。**不是**真正第三故障域；当前实现仍只有单机独立路径/合成见证，本轮未实现真实跨物理互证。无新增购买或外部付费。
- 是否另设真正独立故障域、不可倒退/可恢复的最少撤回见证须另获本人明确许可；额外费用、访问边界、备份和故障策略先说明。不要给任意第三方云上传秘密、模型或聊天原文，也不自动购买资源。
- 旧服务恢复只在未发生新 F3、可信双端证明无任何新写入、撤回或不明外部副作用、两端新槽保持关闭且本人**另批恢复**后考虑：保留原 #189 drop-in、原配置和原活库，按已核实的原两 unit（先 amadeus-daily79.service 内部健康后 amadeus-ip-edge.service）及旧 PC #162/r2 恢复；Bridge 另批。绝不恢复 F0 旧快照覆盖新业务、清零QQ或从未决状态重发。发生新写入/撤回/未知副作用、分区/见证缺失时，保持维护、向前修复，不回旧库。

本清单不包含真实上线指令。所有模式均不改变任何真实状态、启动或停止真实服务、触发 SSH、付费或QQ。
