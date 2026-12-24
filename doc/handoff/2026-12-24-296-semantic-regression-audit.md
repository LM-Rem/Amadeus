# 2026-12-24 · 真实语义上下文与历史安装回归独立审计 #296

状态：已完成

## 任务与基线

- feat/plan-history cb2dc4a，接续 #233/#275、#287、#284/#292。主控 WSL 整仓 2076 项，4失败/49错误/69跳过，日志截断只知 #233 末尾三失败和历史冻结/环境类别；不可据此判定全仓绿。任务是复现、区分真实功能问题与过时断言/冻结快照，并修具体历史测试，不重跑整仓。保留 #293/#294/#295 及他人所有未提交工作，未碰真实业务数据、服务、密钥、模型、外网或付费。无提交、无推送。

## 改动与决定

- Windows/WSL 原 #233 都 3/6 失败，均为 #275 具象回忆证据优先预算对实际 prompt 的紧凑标签/警示变更：旧 `语义相关候选（尚未证实与问题相关）`、`否定含义` 与新 `语义候选（需核对）`、`核对原话主体、时间、否定和对象` 不同，真实语义防护未撤销。审阅 #275 代码与交接，前置守卫仍把相关度与事实分开、核原话主体/时间/否定/对象、证据不足坦白并明确未列全不代表不存在。
- 仅调整 `tests/test_web_semantic_context233.py` 的实际输入测试，不改生产语义代码。不使用生产常量作自证：解析实际 system_prompt 的逐条 JSON evidence，检查角色、整句原话、源节点、记录而非事件日期、TZ、新候选标签与 raw 不混淆，一致检查系统警示在第一个 evidence 之前，不能由候选原话冒充。先前模型测试 oracle 的负例/弃答仍留；新增两负例确实无 evidence 入模，错误高相似源仍持真依赖，不把近邻当事实。保留原跨端撤回、独立用户提问留存、禁 embedding 默认/失权、HTTP 失败词法降级、非重入门禁；增强撤回发生在生成和提交之间时本地 head 无增加且包括隐藏/invalid 在内无任何新提问或答复组件。并不把合成模型遵守提示当实际模型合规证明。
- `tests/test_daily85_packaged.py` 与 `tests/test_daily_cost_floor88.py` 修历史 fixture 不再将演进工作树当历史已审包：独立存在的 #85 外包 SHA `bbc07503d64836d60db04c02d8820ef4e70761a12568493e03c7efc0b6574acc`，内 runtime SHA `db72bdbf85ca9a8c1db5b4453fae8f1b1b95ddc554d0023f1b7e3a7d39a6d4c6`，核实际内外 hash 与 runtime.sha256、成员表；历史 #79 原 slot 则复用既有审定 #81 公共固定源码/外内摘要。#88 的实际 ops88 与基准 #85 runtime 字节均来自已核历史包，首次 stage 必须复现 #85 原内哈希，原测试第二槽的纯 CSS 合成与旧#79切换/旧版本拒恢复均保留。独立冻结包缺失以具名 fixture skip，已存在但摘要不符则失败。没有重建、更新、重新钉住旧审阅、绕开扫描或重写历史码包；专门验证当前未审源 `unreviewed_current_sources` 的 `test_daily_provider85.Shape` 原样保留。

## 验证与限制

- #233 更新后单模块 Windows 6/6（8.820s）、WSL 6/6（3.235s）。最终增强后 `python -B -X utf8 -m unittest -q tests.test_web_semantic_context233 tests.test_web_memory_semantic229 tests.test_web_memory_component_index223 tests.test_web_memory_component217 tests.test_web_component_evidence_reply218 tests.test_web_component_recall_priority275` Windows 55/55（91.939s）、WSL 55/55（13.466s），只用合成假 localhost embedding、真实 native 上下文/提交与两个临时 SQLite 源。
- 只读环境验证：Windows tkinter 8.6，WSL `find_spec("tkinter")` False，属该 Linux 环境缺 GUI 依赖，不是一位产品用户真机桌面失败。#85 当前待包源码与历史 reviewed85 pin 有1文件不同，既存冻包 SHA 匹配；`test_daily_provider85.Shape.test_archive_contains_fixed_acl_only_code_and_reproducible_manifest` 1/1，正确拒未审新源。未安装依赖或重新审定历史包。
- 历史修复专向 `python -B -X utf8 -m unittest -v tests.test_daily85_packaged tests.test_daily_cost_floor88 tests.test_daily_provider85.Shape`：Windows 8 项中2通过/6 Linux-only跳过（0.337s）；WSL 8/8（11.912s），包括旧 #85 实际隔离 CLI staged 安装/登录/备份验证与 #88 五项实际归档、成本门禁、认领维护、旧源禁止回退结果。没有任何付费调用或正式服务。Windows 平台限制不是跳过失败的变通。
- 整仓的第四项失败和其他未保存的49错误分类未知，不能推定都是环境/快照；用户项目整体仍不报告全绿。实际模型长记忆/语义准确、正式服务验收和全仓回归须由主控另行汇总。

## 断点与下一步

- 三个独立测试文件（`test_web_semantic_context233.py`、`test_daily85_packaged.py`、`test_daily_cost_floor88.py`）已修改并实际通过指定覆盖范围；其他生产代码/冻结包/历史签审不动。本轮结束，无后台任务、无真实旧源接触。
- 主控可在全部源稳定后用日志保留完整的原生 Windows 整仓结果，区分真正逻辑故障与平台限定、固定历史包缺失；不为通过率重新钉旧摘要或把真实功能错当文案漂移。
