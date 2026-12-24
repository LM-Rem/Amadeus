# 2026-12-24 · 本机多语种语义召回与增量分量投影 #265

状态：已完成

## 任务与基线

- Dot 子代理，feat/plan-history，HEAD cb2dc4a。承接 #229/#233/#248、#261 统一推理槽。真实合成5问上一轮仅原词正例成功、中文同义及日语改写没召回原证据、两个负例正确弃答；目标使真正原证据可候选召回，不把相似度冒称事实。
- 未下载、启动或运行真实 embedding/LLM，未读真实历史、素材、账号、未费、未部署。主控独立获一次 #266 权重下载及合成向量许可并执行：Qwen3-Embedding-0.6B 已装639MB、CPU size_vram=0、维度1024；11条合成含干扰记录中三正例均 Top1，原词 .8977、同义 .5831、日语 .6663（后两项旧 .7/.86 阈值及 margin 会漏），负例其他候选 Top1 .5145。此为主控已报告的**向量候选**结果，不是本轮实际回答准确率。用户尚需另行授权 #269 联合五问；本轮只用 fake HTTP，未再调用真实模型。保留 #263 已冻结包及现网。

## 改动与决定

- 新增 amadeus/web_component_multilingual_semantic.py。MultilingualEmbedding 重用 #229 固定环回、已安装且已驻留、本机 GGUF model/digest/embedding 能力与输出形状的新鲜权重核验；CPU=True 时还要求 /api/ps 的 size_vram=0，并逐次 /api/embed 指定 options:{num_gpu:0,num_ctx:1024} 和 truncate:false，绝不修改全局 Ollama、启模型、拉权重或替代远端。正文仅现有完整原话、不附指令；查询使用 #266 同款通用英文个人对话检索 instruction（assistant 查询独立 assistant-authored 指令），无样例专名/答案映射，recipe conversation-recall-en-speaker-v2 绑定模型权重。仅完整记录≤2048 UTF-8字节、CPU保守估算≤900tokens；过长跳过并明确覆盖不足、绝不截断。暂时未驻留/IO失效不额外重试，词法 fallback；观测到精确命名权重 digest/维度更改则清空整个派生投影，不使用旧矢量。
- PersistentSemanticMemory 是每节点独立、受保护且可删除重建的 SQLite int8 派生投影，不复制原话，不同步/不作为主账本或事实。精确 Ref、角色、模型身份/recipe、向量字节/位数/norm/校验 seal，配置 identity 包 pair/node/model/digest/dim/roles/cap。SQLite secure_delete、DELETE journal、单进程、内存 temp/cache；明确新派生文件路径，用过的其他库/权威 floor/词法索引均禁止复用。默认16,384条、最大32,768条，量化载荷总 cap128MiB、SQLite 页 cap256MiB；实际1024维默认载荷16MiB。已有普通全库词法检索仍独立，不把语义容量称为永久全库。向量非加密/匿名化，文件不宜外发或进入约定之外的备份；secure_delete 不等于底层SSD法证彻底擦除。
- 源增长按 native event rowid 安全增量游标，逐次最多8项、扫描128原生事件；验证原生 revision/stamp/head/received 与各合法状态计数，小幅纯 append-only 则从旧游标增量推进；乱序、状态变化或重建逐页立即核对并清理撤回/退休/无正文 Ref，保留仍有效的精确向量并重新枚举。回退/底层身份不一致时完全拒绝或清空重建；构建、检索及正常覆盖 status 都会同步权威（已撤回派生向量在下一次可信刷新清理，而非同步前能作事实）。最终模型上下文仍按原生同修订冻结/实际源读回/派生提交验证；语义结果不能创建审核、主动联系或工具权限。旧独立用户原话可继续按词法检索。默认关闭，不自动扫描真实资料或后台启动模型；显式宿主维护 build_semantic 可分批初建及增量。
- 检索调整候选级低阈值（默认 .45，可信可调范围 .30–.99，**不是事实置信度**）和 top3，而非旧高阈值/硬 margin 拒绝；竞争接近只标歧义，原文证据才许判断。完整自然问句安全且具体时一次 embedding，独立词法仍是至多2关键词，可选本机 planner；不把每条词法词也做向量。明确回忆但无可提取精确词仍可用完整问句；泛问候、模糊旧事、敏感/引用/私密、无关普通聊天不开语义。用户单独问角色说过什么才使用明确允许的 assistant 来源与指令；默认索引 user/agenda，assistant 需另显式配置。保留强词法排序，在明确选语义候选时最多为2条非词法候选留位；受同一 token/源引用预算限制，实际未入模的提议不写依赖。实际提示中候选有真实记录日（非发生日期）、角色、原话，并特别要求核对主体/时间/否定和对象，竞争歧义不得凭排序断言、未覆盖不得断言不存在。刻意相似但不具答案的负例完全可能成为候选，必须由实际原文和模型质量验收拒答。
- 持久宿主可信配置：SemanticConfig(...enabled=False,cpu=True,...) 默认关闭。仅可信启动配置 persistent_host(...,semantic_config=...) 构建 store/lexical 后并认证前绑定 Daily.bind_semantic_config，运行器 bind_semantic(semantic,automatic=True) 同一 store/index，真实普通 Web/PC/QQ 入口根据当前自然回忆意图进入。提供 trusted Daily.build_semantic(access,batch=8)，不新增外部页面开关或模型可调用任意路径。共享 #261 IdleSummaryHost 推理槽，即便未启动摘要也共享一个前台槽；不并发抢占 LLM/TTS 的 GPU。登录撤权/私密切换、设置改变、取消及可信访问失败清派生投影；正常宿主关闭清全部会话与授权后有序关闭并保留普通向量以便重启复用，错误/旧恢复不把缓存作为依据。正常 owner-only GET /api/live/status semantic_coverage 返回已建条数/容量/roles/是否覆盖当前授权范围/partial/skipped、lifetime_semantic_full=False；日用 meta-context 显示「语义已建N条（未命中≠不存在）」，私密不输出这些状态且不检索。
- web_component_evidence_reply.py / web_component_daily.py / web_component_persistent_host.py 最小接线，与 #268 共享源码协调并已交回，未修改旧 #229；web_memory_plan.py 只追加通用中日关键词/同义描述策略，保留具体实体而不编日期或专名、去掉「记得/以前/在哪里」通用问法，最多原2词，**没有增加规划或主生成次数**。新共享源已交主控 #271。#269 可在 #263 空槽仅替换新模块、#265 当时运行器与 planner 提示，使用本机真实隔离模型任务（未获授权前禁止）；主控后续版本保留。
- API：PersistentSemanticMemory(path,store,index,SemanticConfig(...,enabled=True),allow_create=True)；runtime.bind_semantic(sem,automatic=True)；runtime.build_semantic(可信普通 LocalAccess,batch=8) 分批；实际 generate 无需 HTTP 提供 Ref/任选模型或语义参数。关闭或未配置不走新增路径。

## 验证与限制

- tests/test_web_component_multilingual_semantic265.py 最终新专项 7/7 Windows（26.949s）、WSL（1.340s）。真正 localhost fake Ollama CPU 元数据及 /embed，单完整问句与日语、同义、无任何精确主题（含内部引号）实窗实际提示、歧义与负例候选警示、通用问候无请求；131条合成跨页持久向量，重启0重嵌、native append 只新增1次合成 embedding、跨节点撤回旧 Ref 不再出现、权重版本变化全清、临时未驻留/VRAM未证拒、隐私撤权清，向量DB不含原文、容量不足 honest partial。实际持久 HTTPS Web 登录/对话有语义候选真实原文、owner-only coverage、正常关闭重启保留/私密清除与私密不回状态；无旧库迁移或实际音频。
- 扩展组 tests.test_web_component_multilingual_semantic265 tests.test_web_memory_semantic229 tests.test_web_semantic_context233 tests.test_web_component_evidence_reply218 tests.test_web_component_persistent245 tests.test_web_component_persistent_qq249 tests.test_web_component_recall248 tests.test_web_component_idle261 共68项，Windows 67/68、WSL 67/68 初轮各唯一失败是新测试曾把特别长且无可抽词的叙述也强求原文进4K极限。实际语义候选已检得，保守总预算不足时仅有候选警示、原文没进入，也不得编答案。这是诚实预算界限，而非失效旧能力；未扩默认预算或删安全规则。将该测试换成短而具体、真实无词法关键词的引号记忆询问，最终新7/7双平台；其余61项初轮均通过。另一次模型版本变化测试因 fixture 忘记把 fake digest 恢复，已修 fixture 且独项/最终7/7均通过。主控统合整仓不由本代理重复。
- 纯合成CPU近邻压力：16,384×1024 int8 (16MiB) 三查询旧实现并行负载实测约3–12.5s，12s操作预算会退回词法；最终单自然问句 + array/operator.mul 无新依赖的同量核心扫描 Windows 0.402s（仅合成数组 dot；不含SQLite/source hash/真实模型/完整端到端时延），故优先仅嵌入完整自然问句，保留词法关键词独立。长史超过16,384默认/32,768硬上限仍能全库词法，不能宣称全库语义；未来需分块/ANN或可选NumPy，经真实负例、性能及撤回验收后再扩，不因指标扩授权。长问句和基础系统提示接近4K时可能没有空间接纳候选原文，必须弃答或主动请用户明确对象；不得把候选未入模当回忆事实。
- 假向量与提示验证不说明实际 Qwen 语义准确率、实际 Gemma 在负例上稳定弃答、长史热冷延迟或真实用户体验。#266已独立证三正例向量候选Top1但非回答，#269合成五问联合真实模型需机主另授权。真实用户历史/实际服务一律未读、未启、未改。

## 断点与下一步

- #265 源稳定交主控 #271。真实配置仍需机主许可、已安装及明确驻留CPU embedding digest/dim、实际单源向量目录大小/保护与独立重建。当前可信维护分批才能初建/追增量，默认不会在每次对话后台自动重嵌整库；后续可安排受控空闲维护优先级并测试抢占。
- 继续验证 #269 五问真实端到端后才决定阈值/负例策略，不能以假向量通过冒称语义功能已实际达到全部成品指标。保持真实生产及冻结包不变。
