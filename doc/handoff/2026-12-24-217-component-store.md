# 2026-12-24 · 分量来源持久账本候选 #217

状态：已完成

## 任务与基线

- Dot 子代理，feat/plan-history，HEAD cb2dc4a；已读维护约定、交接规范、ADR 0027、#140/145/199/212，保留全部已有工作。开工时 112 项工作树改动/未跟踪、空暂存区。
- 新独立 SQLite 身份与新协议，建立仅普通、可持久、精确版本分量及直接依赖；不改 AMF1/AMF2 s3/s4 或 #216 冻结候选，严格隔离合成实验，不打开旧业务库、不接生产和模型、不提交与部署。主控登记交接索引。

## 改动与决定

- 新增 amadeus/web_memory_component_store.py、tests/test_web_memory_component217.py、research/clients/web_memory_component217_bench.py。新格式 app 0x414D4635/schema1；独立 floor app 0x41434635。同 pair UUID 两节点独立账本，事件严格 origin 与不可变 seq/event ID，一种分量+逻辑 op 不可改。
- 原始正文只存在事件正文，派生投影只存来源元数据。一条 add 记录由 (kind,operation,origin,digest) 识别；kind 仅 user/assistant/agenda/summary/claim，digest 绑定原文、实际直接来源、日程版本、受信 recorded_ms/written_ms。UTC 毫秒分别表达原记录时间和本账本写入时间；普通 native 写入由本机取时，迁移合成构造可保留来源时间，不代表可信全局壁钟。seal 绑定除正文外全部 envelope，正文必须核对 digest；SHA 不是认证签名。
- 固定字段 protocol/pair/node/seq/id/action/component/parents/agenda/target/recorded_ms/written_ms/seal/body，protocol=amadeus-component-v1。add 当前用户与角色分量独立；角色分量必须直接引用本轮用户，另最多总计 32 个直接来源；claim/summary 至少一个父来源；user/agenda 无边。withdraw target=[kind 或 turn 或 agenda_subject, UUID]；撤回 turn 清两分量，后续相关生成对象经逆边失效，不擦掉它们的独立用户原话。确切来源未到、缺序、循环、错误摘要或撤回均不可使用；已认证对端的 typed null 正文作为不可逆擦除标记。早到撤回立即执行，即使缺序；缺序 add 不允许使用直至补齐。
- 日程多线程/双节点冲突以 (epoch,Ref.key) 确定同 subject 当前版本；旧版本保留 retired 原文供可信所有者显式历史核对，旧生成依赖失效，不能主动跟进或注入普通当前事实；subject 删除全部版本。显式核对原定和历史的专有模型授权需下一阶段，不能当成已完成的日程语义。
- 本地原生接口 freeze/append_turn/append_derived/append_agenda/withdraw、describe/read/status；近期 recent_turns 仅完整有效的实际 user/assistant 双分量，返同一 revision，并可在 freeze 时再次绑定；references 分页有据；agenda_versions/inspect_agenda_version 只供可信 owner 核对历史。冻结输入一票一次、短时有界，提交同事务验证精确 Ref/原文/当前修订；private 模式拒绝并清票。直接边投影可从同账本重建；独立 floor 通过 SQLite ATTACH 的 DELETE rollback journal 同事务提交双端水位及随机链戳，严格拒绝旧账本配新水位，恢复双份旧文件仍需外部见证。独立 witness 必须置于业务恢复范围之外。
- 所有接口只供可信宿主使用：传入的 authenticated_peer 不是网络鉴权；调用方必须确认真实个人授权、普通用途、角色真实输入、源许可及节点认证。未接 mTLS、API、真实模型、旧版本迁移和用户数据；本候选不提供硬盘取证级删除保证。新旧 schema 身份拒开；无自动修复旧库。

## 验证与限制

- Windows、WSL 各 22/22：14 项本轮持久 SQLite 专项、8 项 ADR 元数据图原型。真实双线程冻结/对端撤回后拒写、乱序/空正文提前撤回、循环无正文 元数据与错误摘要、复合冲突原子回滚、历史时间篡改、同 op/seq 变更拒绝、日程改期/历史保留/全删、私密和旧主库回滚拒绝、双端重建和重启通过。
- WSL 万轮原生实际 append 及远端同步/replay/withdraw/rebuild/reopen 通过：10000 轮、20000 分量、19999 边，撤回首轮后 9999 后续独立用户原文有效、10001 失效，旧包重放不复活；append 9.824s、远端 replay 5.228s、双端撤回 0.495s、重建 3.228s、对端 DB 48.36MiB（合成短句，仅本机 WSL 不是 ECS 性能）。Windows 同万轮实测也通过：append 140.578s、远端 replay 22.758s、双端撤回 2.392s、重建 11.153s、对端 DB 48.32MiB；计数与 WSL 相同。测试同期并行运行，Windows 单轮事务耗时并非固定服务指标。
- 命令：python -B -X utf8 -m unittest -q tests.test_web_memory_component217 tests.test_web_memory_source_graph215；python -B -X utf8 -m research.clients.web_memory_component217_bench --turns 10000。无真实模型/线上数据/外部调用；未独立运行整仓，由主控统筹。

## 断点与下一步

- 双平台万轮完成。可以在明确新目录接入 #218 联合预算、#219 审批认知与 #221 隔离旧数据转换；正式迁移仍需要独立见证及实际双端预检授权，未知旧回答不能自动变可用。
- 下一轮 #223 使用独立 s5 检索派生模块，不修改冻结新账本基础；批准内容与泛问候/主动资格严格分离。
