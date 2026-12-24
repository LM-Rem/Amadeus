# 2026-12-24 · 离线云文字的明确授权历史证据 #262

状态：已完成

## 任务与基线

- Dot 子代理，feat/plan-history，HEAD cb2dc4a。承接 #239 现有 QQ current-only 云日额度、#219/#222 历史投影及 #217 原生来源。独立 adapter；没有修改 #260/#261 共同宿主、#239 当前路径或此前冻结候选。
- 真实授权仅 QQ 当前消息及已有次数上限，完全没有因此获得历史/RAG 外发许可。真实账号、额度、数据、模型、私有目录及部署不动。仅合成 provider、独立测试台账、原生合成双节点 SQLite。

## 改动与决定

- 新增 amadeus/web_component_cloud_evidence.py。ComponentCloudEvidence 在没有 preview 参数时完全沿用 #239 现有 current-only 双消息协议（即使额外历史设置开，也不自动披露）。默认 history_enabled=False 且原授权仍需单独 enabled。Web/Pocket/私密、权威 PC 未证离线的自动路线全部不借用 QQ 日预算，只有 #239 可信 QQ explicit 或 pc_offline（准确 False）可以进入。现有 provider/真实部署不做改动。
- 额外 CloudEvidenceGrant 是只能由可信认证机主设置入口构造的独立权限，绑定 owner、QQ、native pair、固定已有模型/host/path、明确新修订号、core/work/raw 分类型许可和历史字节上限（最大1800 UTF-8字节含提示）。旧预算本身决不产生此 grant；更换 provider/模型/pair 也不能复用旧 grant。配置关闭/隐私/宿主 epoch 变化使在途失效。独立 consent(owner) 和 approved(owner,preview) 回调属于可信宿主门禁，必须与正常读写、注销、设置变更同锁，不允许由模型或 HTTP 参数自行授予。
- preview(...,core=False,work=False,raw=()) 是额外机主主动选择的本机预览接口，最多一张待确认 ephemeral ticket（有效120s，重启、重新预览、直接 current-only、失效时不可使用）。core 仅基于 #222 important/强度/有效审核；work 依据真实当前 QQ 窗口退窗的工作原话或未完成已审核角色承诺；raw 必须逐条明确指定真实 Ref（最多3，user/assistant/有效 agenda，拒绝 claim 等伪正文和失效来源）。禁止自动检索、模型挑历史、发送全文库、图像/工具调用或近期会话；每组实际来源全部 re-describe。记录日期以 UTC+8 标注，明确记录日≠事件发生日、角色原话≠用户事实且无履约推断。
- 最多4组，整行 JSON 原话且不隐性截断；明确指定 raw 不足预算一律拒绝，core/work 按由 #222 审核规则及预算选取。只带 kind/role/quote、必要 category/expression/completion、记录日期，不带内部 Ref ID、owner、origin channel、策略/确认时序等。逐组 exact_line、source/dependencies、历史+当前总 UTF-8 bytes、保守估算输入 token 数/模式、固定模型/host、当日原额度占用及版本，均在 owner-only Preview 可核对；preview 自身不扣账、不 POST、不生成。原入站文字经过旧模型协议校验，含历史后总输入仍不超过4096 bytes；保守估算非精确厂商 tokenizer 或费用。
- generate(...,preview=...) 仅接受真正的同一对象票据、当前 operation、完整相同请求、同一机主授权/原生修订、可信独立确认；一经尝试签领即失效，伪造/过期/改变 scope 时不自动回退云或另给历史票。先锁内原生 freeze 真正 refs，原预算沿用 reply:op 单次持久 debit（含旧主动/普通请求，16次上限不变）；扣前、扣后、真实 POST 边界、commit 前再次核验授权、确认、路由/日额度、源版本、全组时间资格和整个 payload 字节不变。可信 provider 必须实际 POST 前恰一次调用 guard；未知/迟到回复、撤回、权限变更、损坏结果、重复 guard 或原额度遗失时不提交/不发后续请求、不退款、不换模型。成功 append_turn 绑定同一冻结的真实全父 refs，并不登记新的审核/主动行为/工具授权。删除任何历史依据沿 #217 双节点直接图使派生助手失效，但外部曾接收文字无法追溯物理擦除。
- 已有旧 qwen-flash 继续原非流式无思考/搜索的固定路由，绝不自动切换 qwen3.8-flash；只有测试旧台账已独立明确指定 successor 且额外许可也精确绑定才执行既有 codec。没有创建任何真实预算或新服务、没有网络 driver。

## 验证与限制

- 新增 tests/test_web_component_cloud_evidence262.py，11项全部双平台通过。基于 #239 fake provider + 真正回环假HTTP（POST守门实际先于 localhost HTTP）、真实临时台账和双节点 SQLite。验证 core+真实离窗 work+逐个 raw → 本机准确预览0次扣账 → 一次既有额度 POST → 原生来源依赖提交 → 对端撤回派生失效；源/审核/角色权限修订、机主确认/历史类别/pair/route/字节/输入/伪造/单次签领/TTL、Web/private 拒借权限、当前默认纯文字、扣后 POST 前撤回不出站、已经 POST 后撤回/撤确认/改离线判定不提交、无退款无重发、旧 15 次占用后的16/17边界及 successor 精确既有路由。
- 扩展运行：python -B -X utf8 -m unittest tests.test_web_component_cloud_evidence262 tests.test_web_component_current_cloud239 tests.test_qq_cloud_budget186 tests.test_qq_daily_budget184 tests.test_qq_cloud_route187 tests.test_web_component_lifetime222 tests.test_web_cognition_projection219 -q。Windows 共67项，66通过1旧平台跳过（8.151s）；WSL Ubuntu 26.04 共67项全部通过（1.170s）。
- 只证明候选合同与合成传输策略，不能当成真实历史外发授权、厂商价格或严格金额上限、自然模型回忆准确率、实际 2c2g 时延。每日限额依旧次数而非金额；既有外部账本不得回滚。共享宿主尚未接新 adapter，短 TTL preview 为本机内存单槽、不落盘、不经普通会话返回；未来管理页需要独立认证、明确披露同意与可撤回的每轮确认，同时物理历史外发无法撤回须在启动前向机主说明。

## 断点与下一步

- 当前生产和默认候选都仍 current-only，真实 Web 独立授权/台账未得到证明，不能复用 QQ 每日16次。正式历史接线前另行批准服务商、模型、明确披露类别/配额、管理页面确认样式及实际数据范围；云模型付费/真数据/跨端主库迁移仍须主控及用户操作许可。此次未使用真实 API、账号或材料。
