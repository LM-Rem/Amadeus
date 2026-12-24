# 2026-12-24 · AMF1 已批准冷备离线转分量工程入口 #252

状态：已完成

## 任务与基线

- Dot 子代理，feat/plan-history，承接 [#221](2026-12-24-221-component-migration-prepare.md)、[#247](2026-12-24-247-component-cutover.md) 与 #210 元数据门禁。新增 amadeus/web_component_offline_migration.py、tests/test_web_component_offline_migration252.py、本交接，保留冻结候选。
- 实际正式数据未获许可，本轮只用 #145 停止双端合成 fixture 分别复制出来的独立冷备；无真实状态访问、SSH、网络、QQ、付费或上线。

## 改动与决定

- 工程入口仅接受用户另行明确批准后由可信操作员复制、停写、封存的两个独立绝对目录。每个目录必须预先存在 AMF1_APPROVED_COLD_SHADOW.json 授权清单，原业务文件名 cloud.db 或 pc.db、对应 .sync.sqlite3 保持原样；operator-approved-cold-backup 必须明示 stopped=true、相同批准标识及实际节点和旧库 UUID、这两件文件 SHA256。转换器**不会创建或自动颁发**授权清单，也不会从真实运行目录复制、停旧程序、使用普通会话同意、启动服务或判断运营者已授权。清单是否真实来自另外已获批准的冷备工作，仍由可信操作员保证。
- 两份源路径独立、不互嵌。拒绝相对/符号链接/重解析点/多硬链接/不安全权限、日志旁文件/WAL/超限和不同实际指纹。先复用 #210 metadata-only 预检并确认双方水位数字，然后以 SQLite mode=ro/query_only/BEGIN 只读完整核对健康/schema/精确原身份及互配/watermark/连续序列/全量旧 wire 事件等价/operation 与 compute receipt/源索引/墓碑/红化证明；未知私密表、隔离/异常时钟、held 或 unstable、含歧义的重复 op 一律拒绝整次转换。检查前后源文件和 manifest 均稳定、转换完成也复核，不写源、不从删除内容推测。
- 选举文件完全显式：format=amadeus-amf1-offline-selection-v1、approval 与两冷备相同 UUID、readmitted_user_ops 是明确选定且无重复的旧普通用户原话 op UUID 数组，空数组合法。复用 #221 的保守分类规则：旧助手全不导入（0），共同原话未知的仅留旧库核查；仅明确选定且没有失效/日程依赖、非红化/已撤的独立用户原话作为新分量叶。不会自动推断用户哪些内容需要迁移。未知私密或其他额外表不导入。既有历史普通记录中的隐私判断仍需机主亲自明确选择；不能从过去助手内容构造用户事实。
- 独立全新 target/floor 指定目录，绝不覆盖已有路径。先落不可运行 INSPECTION_ONLY，生成新 pair UUID、cloud/pc 分离 native.db/native.floor；原作者、已选源 op 和 recorded_ms 保留，两个目标均验证原定/当前每份有效日程版本、旧正文逐句/日期与精确版本、墓碑和事件等价。旧 tombstone 即使只在红化 agenda/chat 真实证明中留下而原 delete event 不在库里，也构成新原生撤回证据**不还原任何已删除正文**。两个新端经原生批次同步与逐分量反查后，才生成聚合 inspection-report.json 与受保护 inspection-manifest.json（新 pair、许可/lineage/选举/新目标内部摘要）。转到一半异常留 INSPECTION_ONLY 或 CONVERSION_FAILED，不复用残缺目标。
- 不生成 COMPONENT_DAILY_READY.json、不会移除 INSPECTION_ONLY，#245 持久宿主仍拒此目录；#247 合成协调令牌不能变成真实放行。正式迁移前还需真实 F0-F3、独立外部见证、两实际机之间已认证身份、一致冷备及各外部账本核验；旧 QQ、额度、密码、临时会话及未确认提议不属于此转换，绝不能因新 pair 重新初始化它们。

### 操作约定（仅以后真实获得明确冷备及执行许可才可用）

- 两个冷备清单的固定对象字段：format="amadeus-amf1-offline-shadow-v1"、purpose="operator-approved-cold-backup"、approval=<本次明确批准UUID>、node="cloud" 或 "pc"、identity=<各冷备原始 UUID>、stopped=true、files={"business":<该角色 .db SHA256>,"sync":<该角色 .db.sync.sqlite3 SHA256>}。元数据独立获取及清单写入是受信操作员的前置操作，本命令不制作它。
- 选举文件字段：format="amadeus-amf1-offline-selection-v1"、approval=<同一UUID>、readmitted_user_ops=[<明确批准的独立用户原话op UUID>... ]。
- 仅聚合核对（不产生目标）：
  `python -B -X utf8 -m amadeus.web_component_offline_migration --cloud-shadow <已批准云冷备绝对目录> --pc-shadow <已批准PC冷备绝对目录> --approval-file <绝对文件> --inspect-only --acknowledge-inspection-only`
- 构建仍封闭的新候选：使用相同参数，将 --inspect-only 改为 --target <新绝对目录> --floor <另一个不存在的绝对目录>。不自动扫描、不要求密钥、不连接供应商；错误只返回固定拒绝码，成功报告只有聚合数据、不显示旧 ID、正文、文件系统路径或底层 SQL。
- 演练安全边界延续旧 **每端全量最多2048个事件、单文件最大64MiB**；超出拒绝，尚无海量分段迁移器。两个新目录地理独立与外部见证由正式迁移控制器另行验证，本机临时子目录不冒称物理跨机独立。

## 验证与限制

- Windows、WSL Ubuntu-26.04 各 **21/21**（#252 专属8项，#221 6项，#247 7项）：`python -B -X utf8 -m unittest -q tests.test_web_component_offline_migration252 tests.test_web_memory_component_migration221 tests.test_web_component_cutover247`。
- 实际合成两份冷备、工程 CLI inspect-only 和 convert 真实子进程、源文件字节不变、明确选 user/0 assistant、拒无marker/错批准/同目录/嵌套/超限/未经授权依赖原话、同水位正文不同、未知私密表、隔离与日志旁文件；真实旧日程原定现定、删除及只有 redacted proof 没有 delete event 仍产生正确墓碑，两个新 SQLite 的真实精确来源核对。生成物一律隔离，检查未出现任何生产 READY。未做真实服务器/PC数据、真实备份容量与真实生产切换验收。

## 断点与下一步

- #252 入口完成，可作为后续真实申请迁移前提（只读预检 -> 用户明确同意两端冻结、复制、明确选举 -> inspection-only 转换 -> 独立两端审核 -> 真正另行授权的 F0-F3）。当前工程验证不授实际迁移许可。
- 仍须取得真正冷备/停写权限、两实际机及外部见证可信认证、真实容量适配、QQ持久状态及额度/去重的同权威迁接和用户验收。绝不可直接用转换文件目录覆盖旧生产路径或修改正常日用启动。
