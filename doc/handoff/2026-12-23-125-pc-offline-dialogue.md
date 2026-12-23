# 2026-12-23 · 电脑副本独立离线对话

状态：已完成

## 任务与基线

- Dot 子代理，feat/plan-history，HEAD 9e25e5d；接续 #115–123 本地候选。保留全部既有未提交修改。
- 用户要求以成品为目标持续推进；本机模型适配、普通/私密与持久副本。实际部署、付费请求、真实数据、用户设备验收暂缓。

## 改动与决定

- #116 是只读历史/可写日程的电脑回环 HTTPS 入口。现在在同一入口和业务库提供显式 `--ollama-model`，复用已有本机模型就绪检查、普通/私密上下文、双语解析及 #120 输入来源提交事务。默认不探测模型，没有付费/远端备用。

## 验证与限制

- Windows **12/12**、WSL Ubuntu **12/12**：`python -B -X utf8 -m unittest -q tests.test_pc_offline_dialogue tests.test_web_live_replication`。五项新增：无云时的模型就绪筛选/标准 Ollama HTTP 协议/普通对话/冷启动去重；私密最近上下文与原始 DB 文件无样例正文/退出后恢复普通、重连后只有普通问答合回云；模型生成中改期，原答复不落库；当前轮、注销、换模式和跨会话隔离；Esc 先于 start、CSRF、模式不一致、私密空闲过期。另有七项原 #116 同步测试无回退。
- Windows 实际 Edge DOM：`python -B -X utf8 -m research.clients.web_replica125_ui_smoke` 与旧 `research.clients.web_replica116_ui_smoke` 均通过。新场景含两个可选模型、普通双语呈现、私密清屏、Esc 中止、注销清草稿。每个场景用临时 Edge 配置与合成 fetch；独立 Python 套件走真实 TLS/HTTP + 真实节点 mTLS，不把两者合称真实模型整链。
- 修复 Windows 测试结束时临时 Edge 配置句柄晚于主进程退出导致的清理竞态；限本工具刚创建的临时目录，有限重试。

## 断点与下一步

- 涉及 `amadeus/web_replica_dialogue.py`（新增）、`web_live_replication.py`、`clients/replica116/`、专项测试/浏览器烟测。操作方式、适用范围及隐私限制见[日用 Web 双向副本](../日用Web双向副本.md)。
- 启用例：给同一 `serve-pc` 命令加 `--ollama-model gemma4:12b-it-q4_K_M`，已驻留本机 Ollama 后登录、刷新模型。仅新增本机文字对话，非离线语音/Live2D 完整验收；未拿实际模型生成、未读真实库、未联网部署或付费。待获准后可用真实模型/真实节点单独验时延和长时运行，此前不需要用户动作。
- #123/r2 是之前的冻结证据，不因当前工作改动或复用摘要。新版离线打包须在新清单加入 `amadeus/web_replica_dialogue.py`，重新冻结/验包。无需变更 AMF1 线协议或迁移库。未暂存、未提交、未推送。
