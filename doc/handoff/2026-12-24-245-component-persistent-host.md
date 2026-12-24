# 2026-12-24 · 分量日用持久宿主 #245

状态：已完成

## 任务与基线

- Dot 子代理，feat/plan-history，HEAD cb2dc4a；继承 #237/#241/#242。开工工作树212项修改/未跟踪、空暂存区；保持 #231 冻结、其他代理源码和既有生产数据不变。
- 新独立显式持久候选宿主，复用新组件日用与后台，不使用 temp preview 自动业务初始化。只打开明示专用目录内已经存在的有效分量账本与两个独立见证，拒 inspection/旧库/缺失见证；真实配置/启动/迁移仍未授权。

## 改动与决定

- 新增 amadeus/web_component_persistent_host.py、research/clients/web_component_persistent245.py、tests/test_web_component_persistent245.py；不改 #241/#242/#237 源和旧业务目录。NodeSpec 显式绝对路径、pair/node、固定127.0.0.1 TLS（已有证书/私钥），保护目录与普通文件身份/链接检查；本节点 floor、第三见证与业务目录必须非嵌套独立，不能仅靠文件名假装独立故障域。所有祖先的 INSPECTION_ONLY 均拒。需要已有 COMPONENT_DAILY_READY.json 精确格式、pair/node 和候选 purpose、native.db/floor/search.db、外见证、admin目录；绝不自行建业务或派生索引、迁移旧格式、从旧恢复猜测。真实宿主 callable 需 allow_start=True 和受信本机模型 adapter，合成进程 harness 仅允许已标 synthetic-fixture、合成模型且禁止真实语音、额外 runtime 及付费配置。
- OS 生命周期非阻塞单写者 lease（Windows 字节锁/POSIX flock），并发进程拒启动、崩溃不靠 PID 猜测；并查锁文件原身份，拒路径替换。所有认证会话和 turn 仅本进程，重启不恢复旧口令会话/语音句柄。密码由可信调用者内存提供；测试子进程用标准输入，不落盘、不回显。
- WitnessBoundStore 是新宿主专用 wrapper，所有原生公开 append_turn/append_derived/append_agenda/withdraw/ingest/rebuild 前后独立见证。普通与管理直接撤回预写独立 durable intent 后只委托 native super；已有 #241/#242 witness 外层预留同 op 时检测同一 intent、不会递归或重复写，最终 advance 幂等。第三见证不可用不确认成功，宿主最外层 HTTP gate、#241原有 LocalAccess、关键 freeze/export 与撤回前后均复核；不从缓存继续访问。
- 远端真实撤回及可信 body-null 擦除证明在 native 整批入库前以独立保护目录的 per-node ingress-pending 原子文件记录精确事件 id/node/seq/target或component/seal 等无正文元数据，文件 fsync、POSIX 目录 fsync；整批 native 成功并独立 witness advance 后才查验本文件身份并删除。中断/失败保持 pending，启动/HTTP/原文/新提交拒绝，不用伪造本地逻辑墓碑来表示远端精确擦除。Windows已验证文件 fsync 和两进程行为，不宣称目录掉电级持久性。
- 复用 #241 Daily/Server/Handler 与 #242 hidden admin；#241 原有可信 local model/语音接入及默认行为不变。明确不承担真实独立机器部署、网络跨机或用户允许的旧正式迁移；第三独立 witness 的保管与可恢复性须另行确认。独立 assess 扫全部失效 Ref，长库真实吞吐性能尚未验。

## 验证与限制

- Windows/WSL 各7/7 新测试；此前联合 #245六项/#237/#241日用/#242后台 Win/WSL 各25/25。真实不同PID临时 HTTPS 进程顺序打开同一已初始化合成组件库，初始已有旧记忆，随后新增聊天及日程、管理页撤回旧原话；停止并重启后聊天与当前日程保留、撤回不复活、旧 turn 不可用。另在首进程运行时启动同目录第二进程，被 OS lease 拒绝。
- 旧main+本地floor同时从冷备恢复后独立第三见证拒绝；缺失见证/ready marker、inspection-only、旧 AMF2 schema 均拒开且已有业务文件不改变、不创建新库。合成远端先到 null 擦除、再到撤回，外见证真实前后推进；未完成 ingress intent、本地撤回 intent 均在进程监听前拒绝。运行中移走已打开的独立见证后 state 和变更请求都返回拒绝，恢复同文件后继续，未记录拒写日程。
- 在真实后台/日程路由完成外层 witness 分两次调用的删除及 grant revoke，不递归/死锁，外部 durable dead 标记同时有 agenda_subject/claim，pending intent 清零。
- 命令：python -B -X utf8 -m unittest -q tests.test_web_component_persistent245 tests.test_web_component_admin242 tests.test_web_component_daily232 tests.test_web_component_external_witness237。均临时合成，无真实模型/语音/私人库/远端或费用。
 
## 断点与下一步

- #247 协调器另接最终可审计切换，F3 token 仅新普通隔离槽许可，不等于实际生产迁移或QQ恢复；暂不自动生成 marker/改旧库。下一轮 #249 同进程 QQ 合成验证可复用本宿主。
- unresolved local witness intent 或 ingress-pending 的恢复入口尚未实现。必须停写、确认同 pair/迁移 epoch、记录中精确 event id/seq/hash 与本地或对端可信回执一致，完成或原样重送原操作/批次并核验独立见证；不能中途删除 pending、替换新 op 或自动复活旧库，否则仅人工只读维修。
