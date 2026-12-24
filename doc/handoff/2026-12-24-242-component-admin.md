# 2026-12-24 · s5 日用安全管理台接线 #242

状态：已完成

## 任务与基线

- Dot 主控创建候选，Dot 子代理接管当前 amadeus/web_component_admin.py 及 tests/test_web_component_admin242.py；feat/plan-history，保留未提交和已冻结源。承接 #232/#241 日用 HTTPS、#219 认知提议、#243 容量与独立见证。
- 正式服务未改；隔离合成真实 HTTPS、临时库、本机算力替身；无真实用户业务数据、密钥、模型或付费。

## 改动与决定

- 复用已有六栏后台静态布局，独立 mount(server,state) 仅受认证回环 HTTPS；验证原 Host、Origin、CSRF、无代理伪造头，且无普通日用链接。所有源查询/操作须经过当前登录，修改另需要有效10分钟原密码 step-up；错误/频率限制、私密模式、撤销/退出、会话变化严格清理或拒绝，不受未授权请求影响。修复 planner 任意非 get 动作可绕过 step-up 的风险，只有明确 action=set 才操作、expectedRev 类型和值要准确。未配置表情目录拒绝，草稿不发布或发送。
- 统一真实 s5 的普通原话分页和 revision 游标、旧日程原定/当前时间线及改删、回忆检索和逐条完整原话核对。旧 index 限制5项，修正 query/rag 实际请求（真实刚生成 ASCII FixtureMemory244 检索通过），RAG 在同一 store.lock 下复核修订、读取精确分量并附 Ref；非穷举的结果明确 partial。UI 提供真实直接输入 Ref、源全文核对和撤回，已失效助手原话不被复活；保留仍独立有效的用户原文。
- 认知提议/审批/撤销引用 #219 精确父来源，审批前预留 #243 普通写空间；撤回使用保留的撤回能力，不受普通空间不足影响。批准列表显示当前有效或冲突/同义重复暂不供提示，机主仍可查真实原话和撤该权限。被撤提议不显示旧内容。
- 管理端 memory 读写/返回采用 server.gate 与 store.lock 下可信来源，调用 daily.check 保证独立见证前后一致。日程删除使用 daily.withdraw；整段对话撤回以及已绑定见证时 proposal reject/grant revoke，走实际 witness.withdraw 同一确定 ID，不绕过独立外部见证；异常保留原撤回意图而非空重建。独立回滚维护仍须操作员根据见证恢复。
- 本机 PersonaAdmin 正确 .sqlite3 独立路径，挂载时用主控新增 #218 bind_persona_provider 给所有 daily.runs 绑定同一实例并核对；只有真实绑定才 personaApplied。真实本机替身捕获的 system_prompt 实测保存后含风格备注、恢复版本后移除；管理更改清所有旧运行请求，主控 runtime 校验快照版本，备注不能授予新权限。获取未保存默认人格不会创建 DB。

## 验证与限制

- Windows、WSL Ubuntu-26.04 各 **19/19**：
  `python -B -X utf8 -m unittest -q tests.test_web_component_admin242 tests.test_web_component_daily232 tests.test_web_component_external_witness237`。
- 新后台专属9项实际 HTTPS：未登录拒绝六栏资产、普通页面无入口、已登录资源/Origin/CSRF/代理头门禁、错误口令和 step-up 到期；跨会话私密清理；真实近轮和旧分页 revision 变化拒绝，ASCII 和中文 RAG/完整原文可查，撤回后不再出现；日程原定当前及修改删除；提议审核撤销、表情未配置拒绝、只读规划不能仿造写操作；真实本机替身 persona save/rollback 注入；独立见证绑定下撤回 grant/turn；旧日用和独立见证测试全通过。脚本语法检查在 Node 可用时运行。
- 主控另行隔离空槽整体验证通过，0实际模型/外部调用。真实浏览器长时人工视觉、正式双端后台、真实 QQ 表情草稿发布和生产迁移未做。本轮只对真实可见原文/授权来源负责，后台查原文不是自动授予模型引用。表情目录缺省无连接。

## 断点与下一步

- #242 当前源已完成，可纳入主控 #244 及后续冻结候选，主控核对索引。保持 #232/#241/容量门禁及独立见证的安全边界，正式迁移及发布须另获用户授权。
- 如需进一步细化跨角色因果链接、已拒元数据的机主管理及主动策略控制等 UI，应另起后续交接，不混入当前冻结。
