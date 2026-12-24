# 2026-12-24 · s5 现授权限额内的云端本条文字备用 #239

状态：已完成

## 任务与基线

- Dot 子代理，feat/plan-history，HEAD cb2dc4a。承接 #238、[#235](2026-12-24-235-component-qq-dialogue.md) 与 #232，冻结 #231/#235 不改，保留其他未提交工作。
- 新增 amadeus/web_component_current_cloud.py 和 tests/test_web_component_current_cloud239.py。仅独立候选、合成 provider 和既有 DailyQQCloudBudget。实际 QQ、云、费用和数据不动，不新增预算、授权、模型、密钥或真实网络驱动。

## 改动与决定

- ComponentCloudCurrent(store,existing DailyQQCloudBudget,owner_id=...,provider=...,enabled=False) 使用已经核验 owner 和固定模型/北京 workspace 路由的原日台账。不会重新创建、修改、换模型或重置台账，默认关闭。CloudCurrentAccess(owner,channel='qq',reason='explicit'|'pc_offline',guard=host_gate,permission_stamp=...,pc_online=...,mode='normal') 仅可信真实宿主设定；旧 QQ 专属授权不能扩到 Web/私密/Pocket，禁额外图片/消息/工具参数。
- 显式选择云，或宿主独立确认 PC 在线状态精确为 False 才可尝试。None、异常、在线、模型未就绪/超时/其他本机失败均不是自动回退权限。过程中权限 epoch、模式、离线结论、固定模型/端点及现存授权反复核验。已有旧 qwen-flash 不自动替换 successor；仅当台账本身已经明确绑定 qwen3.8-flash 才使用其既有严格协议。此处没有实际外部调用或获得新模型的授权。
- 请求只包含两条消息：现有固定静态 amadeus.web_dashscope_text._ROLE + web_cloud_text._GUIDE + _PAIR，以及本次普通用户原话（沿旧协议输入校验）；程序不读取持久正文，不取近期/历史/RAG/工作摘要/日程/记忆提议或图像，不调用 planner，不把 owner ID、渠道、来源标识、密钥等附入正文。非流式、禁 thinking/search、n=1、固定最大输出128。qwen3.8-flash 沿已有 web_qwen38_text 严格当前文字 codec；qwen-flash 强制模型一致、单一结束完整的 assistant 双语 JSON，不接受工具字段/推理输出，使用正常对齐检查，无能力自授。
- 先验证当前 op 尚无普通分量或撤回印记，冻结空历史来源票据，再用原预算精确的 reply:op 请求键**先扣一次**，延续历史已占（含主动与旧回复）及 UTC+8 16次上限、不明不退款。扣后核查实际持久槽仍存在、授权正确、native revision 未变，可信 provider(host,path,body,cancel,before_post) 需在实际 POST 边界**单次**调用 before_post 守门。此轮仅合成 provider；真实驱动如未正确使用 POST 守门禁止上线。
- 回答完成后又核验授权/取消/额度/路由/原生冻结版本；任何失效、未知传输、错误双语或模型不符都不保存普通回复，绝不自动重试。旧已扣 request 仍占槽（跨日也不因旧 ID 再扣），已提交或撤回的原生 op 阻止重放。成功使用 s5 native append_turn 空历史票，生成答复实际直接父来源是本次 user 分量，不冒称利用旧记忆，不建立提议或工作摘要或任何自动工具行为。返回 {user,answer,route:'cloud_current_only',history:0}，Web 可以凭正常已授权 source Ref 回读；实际 QQ 送达需继续走 #235/旧 Outbox 回执，当前未改冻结入口。
- 新适配没有挂到现网或默认路由；现有 QQ 帐号/余额授权和数据披露范围必须在后续正式接线时复核，Web 云能力如需启用需独立明确证据，不借用 QQ 日额度。

## 验证与限制

- Windows **39通过、1旧用例平台跳过**，WSL **40/40**；#239 专属 **9/9** 双平台通过。命令：
  `python -B -X utf8 -m unittest -q tests.test_web_component_current_cloud239 tests.test_qq_cloud_budget186 tests.test_qq_daily_budget184 tests.test_qq_cloud_route187`。
- 合成真实 SQLite 和禁 HTTPS fake provider：实际两消息 payload 检查，不含 planted 旧历史或 owner 设置；同库 Web LocalAccess 回读、双端同步，撤无关历史不影响本轮，撤当前 user 后派生失效；旧 proactive/reply 已用15槽保留，第16真实扣后 fake provider 才可调用，第17拒；已占旧 reply ID 无重发，跨日未知也不重试；关闭、Web、私密、权威在线或未知不得出站；取消、身份/路线变更、原生修订变化、额度授权撤销、固定模型不符、未获 POST 守门、重复守门及合成扣后槽丢失拒发/拒提交，无退款。
- 测试用独立临时预算库预建旧授权或先占用，并非对真实台账授模型或扣费；未访问真实模型、账号、密钥、日志正文。原日台账仍必须按既有操作规范保留独立证据，不能从旧备份回滚额度；扣后槽检查并非完整跨备份防回滚机制。实际提供商内容质量、金额计费上限、访问权限和部署/传输中断未验。旧模型日额度是次数而非金额；不可用新服务或新模型名绕开原预算。

## 断点与下一步

- #239 隔离候选完成。主控后续可信 host 只有在前置授权、已绑定 owner/既有 daily 台账和稳定 PC 离线确认具备时，才可接本模块；与 #235 输入领取/原 receipt 去重、发送/实际收据结合，以 #238 权威本机桥优先。云失败不自动重试或切换模型。先通过合成宿主再请求正式运行授权，Web 范围仍关闭。
- 用户正式部署/真实模型、账单/接触真实普通内容和跨设备迁移、设备和网络验收不在本项授权内。
