# 2026-12-24 · 新组件经已认证电脑本机算力桥 #238

状态：已完成

## 任务与基线

- Dot 主控，feat/plan-history cb2dc4a；#211 的旧桥权重票据已经保护扩大的短期内容，#218 s5 新运行时需兼容用户现有云端+在线电脑算力，无需 GPU 云服务器。
- 仅新独立 adapter；不接真实 ECS/电脑桥，不启用真实模型或 API。

## 改动与决定

- `amadeus/web_component_bridge_model.py`：ComponentBridgeModel 继承 LoopbackModel 的预冻结本机权重语义，现有可信宿主提供已认证 PCBridgeHub 并固定模型。实际历史编排前取得 worker instance + verified weight digest，派发只允许 local_history_llm，执行端仍需原 #211 真权重核验，结果前后检查；旧 bridge 和同名换权重拒绝，不转云或退回旧普通 llm 路由。
- 适配实际组件生成和提交，后续需由现有认证入口绑定、模型列表及工作调度。不要把模型配置或 raw history 传给无权 worker；语音、表情、视觉由独立新句路径接入。
- `tests/test_web_component_bridge_model238.py` 用原 PCBridgeHub packet/claim/finish 加真实新组件 SQLite，合成返回，未通知外部。

## 验证与限制

- Windows/WSL 各4/4：云角色从实际 s5 运行器发 guarded local-history job，精确老源记录，合成回执正确提交；旧 worker 零 job、换 digest 领取无正文、源触发撤回时已在途结果不提交。双平台通过。没有连接实际桥、ECS 或真实模型。

## 断点与下一步

- Win/WSL 已通过，供 #232/#235 正式适配阶段用；旧 Web/QQ 日用入口照旧。