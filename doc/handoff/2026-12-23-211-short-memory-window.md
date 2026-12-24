# 2026-12-23 · 本地路由近期记忆 Token 滑窗 #211

状态：已完成

2026-12-24 完成本机候选；未部署、未迁移。

## 任务与基线

- Dot 子代理，feat/plan-history，HEAD cb2dc4a；接续 [#209](2026-12-23-209-admin-settings-candidate.md)。保留已有变更，冻结候选不变。

## 改动与决定

- 仅已选本地普通对话按实际序列化输入预算选完整历史轮。静态人格/双语输出不变；云和自定义 API 不扩历史。私密只用它自己的 RAM 历史，不扩大留存。依赖限 8，撤回检查照旧。

## 验证与限制

- 仅使用合成输入、隔离存储和假模型。不访问真实数据库、模型、付费 API、现网或用户终端。
- Windows 与 Ubuntu 26.04 WSL 各 **73/73**：`tests.test_web_memory_window211 tests.test_pc_offline_dialogue tests.test_web_pc_admin200 tests.test_web_memory_plan197 tests.test_qq_bridge_intent177 tests.test_qq_core167 tests.test_qq_core178 tests.test_web_live_context`。#211 自身 14 个用例，含真实 PC HTTPS 请求到假 Ollama HTTP、普通 QQ 控制器与队列签领、私密隔离、日程版本失效、退出及变长的系统文字。
- 630 份文档与 66 个需求决策通过检查（外链仅计数）。未跑整仓全量。另一次全链联测撞上并行 #213 新增 105 轮用例的事件分页断言，已交主控/#213 单列复验；不宣称这次联合轮通过。

## 断点与下一步

- 公共接口在 `amadeus/web_memory_window.py`：`TokenBudget.count/message_cost/headroom/remaining`、`local_scope`、`select`。headroom 可为负以拒绝过大的必选内容，remaining 非负便于分配可选层。默认上下文 4096、回答保留 384。本机推理请求包含 `num_ctx=4096` 和 `num_predict=320`。模板及后备计数为估算，不保证等于任意模型的 tokenizer。
- Web/QQ/独立 PC 在扩大窗口前绑定模型。桥上先协商权重能力，任务绑定实例与 digest，发放、执行和回执各自检查；执行前实读仅回环模型元数据。同名替换、旧桥、取消、未知权重或撤回时不重试外发。口令、路由和生产凭据未改变。数据源是受信任本机 Ollama，本方案不是针对同时控制该服务的其他进程的原子证明。
- 旧版、私密、图像、服务端或自定义提供方不扩大历史。最早轮次未被放入不等于遗忘或删除；摘要、长期 RAG 与源撤回由 #212–#215 独立处理。
- 交由主控将工作摘要/RAG/当前系统提示作为同一请求的一部分计入公共预算，继续整合 AMF2；新候选冻结时核对新增模块清单，再做空目录回归。未修改 #209 冻结产物或公用交接索引。协议说明见 [日用 Web 记忆](../日用Web记忆溯源与修订回顾.md)。

### 12 月 24 日恢复

- Windows 合成端点基线 9/9。复核发现旧桥已有实例及模型名门禁，但同名权重更新不能仅靠短时目录缓存作最终证明。本轮只补本机签领、执行及回归，不更新线上版本。
