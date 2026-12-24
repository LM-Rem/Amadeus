# 2026-12-24 · 本机可选语义与词法融合 #229

状态：已完成

## 任务与基线

- Dot 子代理，feat/plan-history，HEAD cb2dc4a；开工 153 项工作树改动/未跟踪、空暂存区。接续 #220 假模型质量回放和 #223 持久词法索引，保留先前项目与冻结包。
- 只新增独立模块、专项测试、合成/回环假 HTTP 验证，默认关闭。没有启动真实 Ollama、访问个人/业务数据、远端请求或付费；新 #233 另行接入本机真实上下文边界。

## 改动与决定

- 新增 amadeus/web_memory_semantic.py、tests/test_web_memory_semantic229.py、research/clients/web_memory_semantic229_bench.py。仅标准库，可选本机已有 Ollama API；没有模型资产打包、向量数据库或常驻任务。
- 可信宿主配置 LoopbackEmbedding(model,expectedDigest,dimension,port)，固定 HTTP 127.0.0.1，无 URL/代理/redirect/远端降级、没有 pull/run/create/load 请求，已安装、已常驻、GGUF、精确锁定 digest 和 embedding 能力必须同时证明。输入前后验证权重、模型和输出形状，出现失效立即丢弃结果并回退词法。要求可信本机 Ollama，不将其元数据当恶意本地服务的密码学远程证明，实际模型 API 尚未运行验证。不主动拉起已卸载模型、不改用户的常驻配置；管理者并发替换/卸载时拒绝旧结果。单次本机操作尽力限制 12 秒预算，无重复请求或免费/付费远端补偿。
- LocalSemanticMemory 默认关闭，仅可信 LocalAccess normal/pc_local，明确配置后手动 build_step 每次最多8项、每项完整≤2048 UTF-8字节（过长跳过，绝不静默截断）；按授权类别轮转。默认只嵌入用户原话及当前日程；角色回复需另行可信宿主配置，派生 claim/summary 不嵌入。内存投影仅精确 Ref 与归一化 int8 向量、不留文字或磁盘向量，维度2–2048、默认4096个向量、最多8192/16MiB量化载荷，不含运行时对象开销；到容量、尚未全建或长文跳过如实标 partial。源变更先核对当前账本、释放已撤回/退休/缺失版本，保留仍有效的精确向量，重启枚举。关闭、私密、撤销本机许可或错误清理投影；宿主应在退出/权限变化主动 clear。
- retrieve 返回 HybridRecall(revision,refs,lexical_refs,semantic_candidates,semantic_only,partial,scanned,fallback)。加权倒数排名融合只用于显式检索；高相似、次名差距门限是启发式，不能证明事实。默认 refs 只选词法（向量仅排序和单列候选），显式 include_semantic_only=True 方可将相关候选列入同一5项预算，并在真实入模前分开标示、同修订冻结、再提交时复核；无资格直接主动联系或自授工具。已观测撤回和授权变更不再提交旧引用；语言模型的事实核对能力需要独立真实验收。
- 假向量量化扫描仅用于估算基础开销，真模型的维数、速度、阈值、语言能力、准确率均未实测，默认保持关闭。

## 验证与限制

- Windows/WSL 各42/42（本轮9项、#223/#217/#218相关回归）。真实环回假 Ollama：禁用无HTTP、未常驻拒绝、错误 digest/GGUF远端属性/embedding 能力拒绝，503/redirect/错误向量/调用中权重变化只有一次 embed 尝试且回退词法，私密/退出/取消清向量、长度/字节上限、类别范围、增量复用、跨端撤回及假HTTP请求中的第二独立句柄撤回；旧候选下一次 freeze/reuse 拒绝。
- 固定三正（原词、无相同完整词的中文改写、日文）及三阴性（未知、歧义、刻意赋予相同向量的错误邻居）：词法正确1/3，错误0/3；显式语义融合候选正确3/3，但错误1/3；默认选入生成正确1/3，错误0/3。这里人为设定向量、刻意构造假阳性，不是任何实际模型的质量或答案准确率；正因误邻居可存在，默认只提供单列候选。
- 最终假HTTP六查询词法 median/P95：Windows 0.84/2.06ms、WSL 0.21/0.44ms；融合路径40.33/76.11ms、6.56/7.45ms；假建库两批次及空补齐中位Windows 27.63ms、WSL 3.59ms。另测4096×384归一化 int8向量载荷1.50MiB，纯CPU近邻线性扫描中位Windows 92.60ms、WSL 66.00ms。共13个本机假 embed 请求，每平台真实 embedding/LLM/外部调用均0，不含真实模型推理开销。
- 命令：python -B -X utf8 -m unittest -q tests.test_web_memory_semantic229 tests.test_web_memory_component_index223 tests.test_web_memory_component217 tests.test_web_component_evidence_reply218；python -B -X utf8 -m research.clients.web_memory_semantic229_bench。整仓由主控统一验收。

## 断点与下一步

- #233 加实际本机上下文预算的独立候选标签和同修订 commit；不接已部署 s4，不改 #231 冻结包。
- 真正语义准确率需另获用户允许，用可信本地常驻模型、未参与调参的中日语料、真实否定/歧义/反例及延迟验证；不得以本次合成结果开启真实日常服务。
