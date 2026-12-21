# 2026-12-21 · 本机增量向量的固定模型证明

状态：已完成

## 任务与基线

- Dot 子代理，feat/plan-history，HEAD 1832260。承接 [#39 混合检索候选](2026-12-21-39-memory-scale.md) 与 [#20 万级检索](2026-12-21-20-local-scope-scale.md)，保留现有源码、安装品和其他代理工作。
- 由小型合成夹具检验固定清单、选定运行环境和每次独立实际执行证明同时具备时，增量是否能安全暂存与复用。正式适配器和默认都不变，无本机服务、模型、GPU、档案和部署。

## 改动与决定

- [独立研究入口](../../../research/memory/pinned_embedding_proof.py)只接受内存库和合成运行器，调用现有 Memory.search、生产排序和来源查询。仅合成查询期间注入评分，不修改默认全量失效；复用与全量对照走同一研究门槛。每次文档批次、查询绑定同一个完整本机清单引用、运行配置、原生维数和处理规则，明确不发送 dimensions；不支持回退到可变别名。结果按修订、键、内容暂存，同次查询成功且规则和提交后事实仍一致才发布。随该内存库退出释放，不创建持久缓存或实际执行端。
- [Ollama v0.40.24 的清单解析](https://github.com/ollama/ollama/blob/v0.40.24/server/model_resolver.go#L95-L141)、[本机内容引用路径](https://github.com/ollama/ollama/blob/v0.40.24/manifest/paths.go#L90-L110)和[嵌入处理](https://github.com/ollama/ollama/blob/v0.40.24/server/routes.go#L1040-L1161)支持完整本机清单引用的源码依据。原生维数在[嵌入处理后半段](https://github.com/ollama/ollama/blob/v0.40.24/server/routes.go#L1277-L1315)。该版本[回包里的 model 沿用请求值](https://github.com/ollama/ollama/blob/v0.40.24/server/routes.go#L1331-L1338)，不是负责本次执行的完整代际证明；标签和运行列表同样只是独立快照。脚本中逐次实际执行信息由夹具独立给出，不是已存在的 API 字段或可信度声明。
- 无任何用户入口、依赖、模型选择/安驻或发布变更。回退只需不使用研究入口。

## 验证与限制

- `python -B -X utf8 -m research.memory.pinned_embedding_proof`：7/7 通过（0.21 秒是合成测试执行时间，非产品指标）。20 条可用合成资料；空缓存编入 20，暖查不重编文档，改单条重编 1，对照重编 20；产出相同顺序、来源和浮点分数。撤回后不再发送或参与查询，其他有效资料不重编。暂停标签、异域、过期、旧修订未入模，私密和异域跳过注入。
- 错误清单前缀、别名、远程、换构建／运行器／参数、404、缺证明、查询或第二批截断、错维、非有限与零向量、未提交和并行事实变化全部拒绝并清空模拟候选缓存；伪 A→B→A 两次元数据和 API 回声都显示 A，查询实际证明 B，仍拒绝且后续必须重新全量编码。首次测试把生产来源标记误写为裸原文并修正；加严夹具后修复一次模拟评分适配器的 cache 字段缺失，均未改产品源码。
- 尚未验证本机 v0.40.24 安装、实际可解析的清单与运行器。没有真实权重、原生维数/自然语料、百万事件、跨设备或延迟结论；这项证明只覆盖减少修改后的重编码，不改变 #20 的热查询全扫描。

- `python -B -X utf8 -m unittest -v tests.test_rank_event_parts tests.test_retrieval tests.test_dense_score_parity tests.test_cognition tests.test_reconsider tests.test_self_view`：27/27。仅跑定向回归，未串行抢占同机整仓或打包任务。
- `python -B -X utf8 tools/check_docs.py` 与 `git diff --check` 均通过。

## 断点与下一步

- 标准 v0.40.24 未提供每次调用的独立执行证明，因此 #39 **继续禁用**，不做实际新增服务、升级、自动下载或不可靠的前后查对。未来仅在具备可验证执行约束和明确授权时再建隔离候选，如不可得便沿用现有失效策略。暂无用户操作、进程或包。

