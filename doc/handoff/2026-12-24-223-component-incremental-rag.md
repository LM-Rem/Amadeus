# 2026-12-24 · 分量来源全库增量 RAG #223

状态：已完成

## 任务与基线

- Dot 子代理，feat/plan-history，HEAD cb2dc4a；接续 #212、#217、#218、#219。保留现有工作树、新分量账本及 #216 冻结；仅隔离合成实验，不读真实数据，不接模型/部署，不提交。
- 采用分量级来源的持久有界全库词法索引，明确区分用户原话与角色实际回复；索引不具有权限、主动联系或人格长期确认的决策权。

## 改动与决定

- 新增 amadeus/web_memory_component_index.py、tests/test_web_memory_component_index223.py、research/clients/web_memory_component_index223_bench.py；#217 未改动。标准库 SQLite 派生索引 app=0x41434935/schema1，独立路径、固定 pair/node、仅来源 Ref、词项和频次（无原始文字副本）。带随机键的哈希不是加密或匿名化，不得分享索引文件；已撤回的旧词项在离线索引内可能留到下次 refresh/clear，宿主应在撤回/退出时主动清除，查询永不返回旧证据。secure_delete 不是取证级擦除。
- 单次最多 256 可证明纯新增分量作增量；同源身份与水位、状态计数、held、logical tombstone 都一致才采用。缺序/晚父、复合撤回重放、用户撤回导致角色失效、日程版本退休、历史数据恢复或无法证实时释放派生词项并重建。词频候选最终读取权威源、真实直接边和精确 Ref 后才输出。索引容量仍严格有界（125000 原生事件上限、1500000 倒排项、SQLite 64MiB 页上限）；超限拒绝，不伪造记忆。
- role/type 显式过滤。独立 user/assistant/agenda 分量分别索引，助手曾说过的话不当作用户事实。claim 仅显式批准检索时经 #219 当前有效审核、矛盾抑制及源验证，最多 32 个候选；summary 需可信宿主明确许可并验证 #218 唯一工作摘录原话和标识，不能把任意 summary JSON 当记忆。派生内容不建立普通索引，只当轮验真；已撤销审核不能再引用。
- 接口 ComponentMemoryIndex.initialize(path,store) 或复开同节点索引；retrieve(queries, mode="normal", roles=("user","agenda"), limit=5) 返回 Recall(revision,refs,partial,scanned)。普通宿主必须再按实际证据做 freeze(...,revision=...)、提交时复核，准确标注 speaker，claim/summary 另需按其原话来源与审核重新投影；#218 接入 optional 索引时默认只选用户与当前日程两类，角色事实按独立角色处理。拒绝 private 并清索引；直接时间/数字标识边界、泛问候、无匹配默认不引用。
- 仅词法检索，候选有界、罕见词门和精确原文门；不是同义语义检索、不是自动回忆意图检测、不是主动资格评分。正常日程的 retired 历史核对仍由 #217 专门接口提供，不把过时安排加入当前 RAG。

## 验证与限制

- Windows/WSL 首次综合 #223(7)+#217(14)+#219(8) 各29/29；随后补日期标识（ISO 连字符）、英文单词边界、#218 集成测试，Windows #223 单独8/8；最终 Windows、WSL 的 #223/#217/#219/#218 各37/37。
- 对双端时序和来源复核，覆盖新建和复开不重新索引、追加/复合撤回/迟到父/重放/过期冻结、原话与助手身份区分、审批与撤销、可信摘要与伪造摘要拒绝、私密清除、真实原文无索引复制、旧库格式拒写、旧日期不作当前。
- WSL 0/1000/49994 干扰轮合成原生事件基准，最大100000分量；三档用户原词6/6第一、角色6/6第一、倒序片段6/6前五，7个阴性0误命中。最大档导入真实 SQLite 22.176s，建索引11.523s，六次直接检索中位0.30ms，追加两个分量30.21ms，不重建；索引37.86MiB。撤回最早合成轮后两个作者分量均不可回查。Windows 小库及2012分量各同样通过（2012档建0.401s，直接中位1.35ms，双分量追加9.13ms）。无模型、无外部调用；不是自然语料、真实服务延迟或生产常驻负载。
- 命令：python -B -X utf8 -m unittest -q tests.test_web_memory_component_index223 tests.test_web_memory_component217 tests.test_web_cognition_projection219 tests.test_web_component_evidence_reply218；python -B -X utf8 -m research.clients.web_memory_component_index223_bench。未独立重复全仓回归，主控联合 #218 及迁移候选统一验收。

## 断点与下一步

- #218 主控可用同一 store 的匹配索引实例与读取回执集成实际本机用户入口。持续运行前还需授权冻结、退出清理、跨端撤回和真实路由验收，未接线上 s4 或真实模型。
- 语义召回复测需独立未参与调优的合成/许可样本；词法不命中不等于从未发生，主动回忆由独立认知资格负责。
