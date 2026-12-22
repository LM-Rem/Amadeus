# 2026-12-22 · 云与电脑离线同步统筹及验收

状态：已完成

## 任务与基线

- Codex，feat/plan-history@2eb31a5，接[上轮验收](2026-12-22-04-web-coordination.md)。已有 25 项未暂存、16 项未跟踪，无暂存，保留全部。
- 用户要求 DotMCP 四路 GPT-6.2 Astra ultra 开发双向同步、离线运行和冲突处理。主控仅统筹、规划和验收。

## 改动与决定

- 按路线第 2 阶段，两个独立进程、两套隔离库，云与电脑通过实际回环通信模拟网络分区。保留 W1 单库入口，禁止真实数据、部署、付费和提交。
- 分工为存储与合并、节点服务、前端、集成测试与文档。跨路契约见下。

## 统筹接口

- 保留 python -m amadeus.web --db 路径 --port 端口，增加 --node cloud 或 --node pc。电脑另传 --peer http://127.0.0.1:云端口。两进程各有 AMADEUS_WEB_PASSWORD，共享独立 AMADEUS_SYNC_TOKEN（至少 32 个 ASCII 字符）。仅回环，云不主动访问电脑。电脑可离线冷启动。
- 存储路提供 amadeus.web_replica.ReplicaStore(db_path, node)，兼容 WebStore.state() 和 apply(action,payload)，增加 head() 返回本地最新事件序号整数、received() 返回已收对端连续序号整数、export(after,limit=50) 返回 JSON 事件数组、ingest(events) 原子接收并返回已收连续序号整数、history(id) 返回修订列表。无效和缺口抛 ValueError(英文码)。序列各从 1 起，只导出本地事件。两库全新建立，不能混用 W1。
- 服务路负责节点认证、交换协议、回执水位持久化、后台重连和失联状态。GET /api/session 的 node 为 local、cloud 或 pc。双节点 GET /api/state 与业务写响应附 sync 对象，字段 node、status（offline/connecting/syncing/synced/paused/error）、pending（本地未获确认数）、last_sync（UTC ISO 字符串或 null）、error（英文码或 null）。不得因联通即显示同步成功。
- 浏览器沿用 W1 鉴权，POST /api/sync 请求 {"action":"pause"|"resume"|"now"} 只在电脑可用，仅暂停传输，不阻断本地读写。POST /api/history 请求 {"id":"日程ID"}，返回 {"history":[{"title":"名称","date":"YYYY-MM-DD","node":"cloud或pc","modified_ms":整数,"current":布尔}]}，按版本升序。已删除对象不返回正文。原 W1 模式不展示同步控件。

## 验证与限制

- DotMCP 批次 run_49a20ddc7b58ba548e，主控入口自动改写模型名称，四路实际回报均为 GPT-6.2 Astra ultra / local_windows。已核实[存储](2026-12-22-10-replica-store.md)、[传输](2026-12-22-11-replica-service.md)、[前端](2026-12-22-12-replica-ui.md)、[集成](2026-12-22-13-replica-integration.md)开工。已要求核对恢复身份和删除水位。
- 主控独立 CLI 实测断云首写与重启、交换两次冲突先后、5 版历史、8 条消息、双向删除、迟到事件、错误令牌重配、旧快照读取拦截均通过。分区写入 115 条，恢复后再分别停机写入，双方共 117 条且待发归零。Chrome 两个独立会话实测暂停、冲突合并、历史和删除清屏通过。
- 首轮全仓 839 项 1 跳过。主控发现单侧时钟快一小时导致对端虽隔离，本端却误报同步。#11 增加隔离信号，独立复核两边均为 clock_quarantine 且 last_sync 未变。#12 补同秒毫秒显示；Edge 首次停云重启退出 2，后续复验通过，首次原因未单独复现。最终脚本先验证端口独占可用，#12 连过四轮。已协调补齐协议与验收矩阵。
- 按交接索引保留最近 10 条完成记录的规则，将此前 22 条已完成记录移入历史交接目录，保留正文并调整相对链接。未结记录保持原位。

## 断点与下一步

- 四路均 completed，主控核对 #10–13 记录和代码、测试及截图。最终 python -m unittest discover -s tests -v 共 842 项，841 通过，1 项 Linux Python 3.13+ FIFO 环境限定跳过。Web 专项 46/46。node clients/web/verify-ui.mjs 单机和 --replicas 双节点均通过，外部请求与脚本异常为零。主控 Chrome 两端复验，间隔 202 ms 的两次改期按正确顺序和来源显示。python tools/check_docs.py 核对 362 份文档、66 项需求，本地链接与 JSON 通过。git diff --check 和 git diff --cached --check 通过。
- 入口见[双节点文字预览](../../README.md#双节点文字预览w5w6本机)。仅限回环、模拟文字与日程，未测真实云主机、局域网、手机移动网、真实记忆与音视频。主库和独立同步状态文件同时回滚无法靠本机证明，未实现任意旧快照自动恢复。下轮先用独立可信撤销记录复核恢复，再接电脑模型注册和局域网服务，正式部署另行授权。
- 未暂存、未提交、未推送。交付两个同步模块、三个专项测试及对 W1 文件和规划的增量修改，保留上轮工作。测试进程均结束。回退可继续使用独立 W1 入口，保留双库及各自配套状态文件，不混用数据。
