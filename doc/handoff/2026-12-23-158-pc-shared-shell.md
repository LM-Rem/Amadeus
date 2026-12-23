# 2026-12-23 · 独立电脑共享 Web 外壳

状态：已完成

## 任务与基线

- Dot 子代理，feat/plan-history，HEAD 9e25e5d。接续 [#156 正式配对](2026-12-23-156-production-amf1-pair.md)。用户要求云/PC 几乎一模一样，保留已验证行为，使用隔离测试、不碰生产或真实历史。

## 改动与决定

- `amadeus/web_live_replication.py` 增加显式 `frontend="shared"` / `serve-pc --frontend shared`，默认保留 legacy；项目上层新入口决定何时使用共享模式。共享 HTML 在读入同一份 `clients/live_ui/index.html` 时调整 PC 能力与文案，`/live.css` 直接取同文件字节，不衍生另一份主题。
- 仅增加实名静态资源白名单和共享 PC 控件；沿用已验证的独立后端、会话/同源/端点准入、受会话保护的舞台、按启动能力启用的本地麦克风。独立电脑没有云端 API Key、视频、屏幕和图片入口；通过真正的 disabled（并带说明）或不可见呈现，云端副本不变。`pc_shared157.css` 只补充禁用态与电脑语音草稿面板。

## 验证与限制

- `tests/test_pc_shared_shell158.py` 新增 5 项：同源模板与云 CSS 实际字节一致；所有云 DOM id、标签和 class 保留；PC 两个 JS 和样式精确静态交付；云脚本/云 API/旧页面/未启用 ASR 不提供；未登录不能读取舞台，已登录合成用户可打开舞台；对源与 ASR 会话、能力声明、旧默认回归检查。
- Windows / Ubuntu WSL 各运行 `python -B -X utf8 -m unittest tests.test_pc_shared_shell158 tests.test_web_live_replication tests.test_web_replica_asr134 tests.test_pc_followup148`：均 24/24。仅临时证书/空库/回环 HTTPS，通过入口、登录、PC state 与静态资产实测；已检查 `serve-pc --help` 的选项。未改真实数据、云文件或线上服务；未启动模型或调用 API。视觉和跨控件整体验收由 #161/主控复核，本文不据此宣称真实生产入口已升级。

## 补充验收：旧 #149 云节点 + 新共享 PC

- 为避免电脑上新界面必须同时升级 ECS，新增 [跨槽演练](../../research/clients/web_shared_slot_compat162.py)。Windows 与 Ubuntu WSL 分别运行 `python -B -X utf8 -m research.clients.web_shared_slot_compat162`，均通过；只用合成证书、空库和临时目录，仅允许回环。旧云端实际从外部散列/清单都已核验的 #149 ZIP（SHA-256 `1aa4dd21f2be66954c2ff55e8fc4c50633e7d16590c49d056861d52aac7e1344`）解包，在独立隔离 Python 进程启动；PC 为当前源码的 `frontend="shared"`。8 个复制传输/账本/配对模块与冻结旧版逐文件比较相同（仅统一换行），两端经过各自浏览器 HTTPS 与互认 mTLS。
- 先从旧云同步普通对话和日程，再在暂停同步时让本机协议模拟 Ollama 通过 PC HTTPS 产生普通问答、重复添加同一日程并修改原日程，旧云删除原日程。恢复后双方精确比较：普通问答 4 条，私密问答 0 条，重复日程只显示一次，删除优先、旧修订为空。两个独立服务都停掉重新打开、再次握手收敛，投影仍相同。两平台均观测云 revision 4 / PC revision 5 并在各自重启后保持；这是各库局部视图刷新计数（同批输入只增加一次），不是跨端版本号。初版演练误要求两个计数相等，查明语义后修正为逐条比较业务对象并独立检查两端重启的计数，未修改产品。
- 0 真实模型/付费请求，未访问生产服务、生产证书或真实业务记录。这证明旧云与新源码互通，不表示真机现场已切换到新冻结包。

## 断点与下一步

- 此子项完成。主控应在新冻结槽使用显式 `frontend="shared"` / `--frontend shared`，将两个新脚本、补充样式、原云 HTML/CSS 与原本机舞台/ASR 资产一起闭包打入候选；保留 `legacy` 诊断模式。#149 当前运行槽不变，整合与现场切换仍由主控安排。
