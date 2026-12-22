# 2026-12-22 · 日语语音原响应回执与软预算

状态：已完成

## 任务与基线
- Dot 子代理，feat/plan-history@ba7fe80，工作区包含并行未提交修改，保留原状。承接 [#84 严格语音](2026-12-22-84-daily-speech-gate.md)与 [#87 日用软预算](2026-12-22-87-daily-soft-budget.md)。不访问真实账户、Key、收费网络或 ECS，不改冻结包。

## 改动与决定
- 独立新增 amadeus/web_metered_speech.py；核心驱动 web_cloud_tts 在已提交的单次请求对象持有该笔账本票，消费已有的本次 HTTPS 原始响应；只有完整、合法、有 PCM 且终止帧的字符回执有效才 settle。取消/错误/过期／迟到会 fail 并丢弃音频，未知争议关停新语音及共享账本文字；同一票加锁防止取消与收尾相互重复。已成功结算后才发生的撤回仍丢弃音频，不反转已知真实用量。没有另发联网计量请求、没有写原文、音频、URL 或 Key 入账。
- 语音仅白名单位 characters 为正整数，≤本段预估上界。可选 input_tokens/output_tokens 仅准整型零，不准多余 usage 键、重复 JSON 键、冲突、截断或只给中间帧；完整终止同时确认 PCM 与计量，不把多个中间帧加总。业务绑定当前会话、段、明确软预算同意及所选档和估值；原严格或 mock 同意不能发软预算。见[用户说明](../当前回答逐段语音确认.md)。
- 运维可注入 build_metered_speech(workspace, api_key, soft_ledger, yuan, consent, preflight, enabled=True)，实际均用具名参数；不自动选择。必须每次明示运营校验通过，若文字付费需由经审核外壳显式保证两路径同一 SoftBudget 对象。AMS1 原限长/限次/人工对账门禁和 AMB1 限次并存；#85 将按固定摘要集成。沿用 #86 的媒体元素、装饰器、stop 事件；不加载或上传角色。

## 验证与限制
- Windows: `python -B -X utf8 -m unittest -q tests.test_web_metered_speech tests.test_web_current_speech tests.test_web_soft_budget` 25/25；WSL 对 #89、百炼语音、冻结包专项 23/23。包括一个真正双端 TLS 的本机测试（浏览器 API 与假供应商分别绑定独立回环端口和受信测试证书，后者发送真正分块 HTTP/SSE，返回的一笔 usage=2 入账）；不访问真域名或 Key。其它夹具证明超限/无计量/截断不放 WAV、不再发下一条，尝试撤权时遇阻塞响应立即留争议，后续文字也拒绝。
- `node research/clients/web_current_speech_smoke.mjs --metered89`：真实 Edge 360px 临时配置登录，生成回答后不自动送音，选择确认第二段软预算风险，恰一次经过真实适配器与内存供应商替身，WAV 真实解码后静音播放，Esc 清除；页面外部请求和 JS 异常均 0。未验真实供应商日用计量/人耳试听或移动公网。
- #84 四原始文件 SHA 已于 tools/frozen_daily84_sources 独立核对，#78 原包 SHA 仍为 db12d50af4fa6d9f6f28052a854c0428ab67cabf333d2076ebb8fd703b3657fb。专项时全仓文档检查 458 份/66 决策/链接通过。整仓测试由主控调度。

## 断点与下一步
- #89 源码与端到端离线验收完成；已交 #85 完整文件名单与摘要，由后续独立槽装配。默认不开真实文字或语音；不将单次真实探针视为日用授权，不自动启用软预算、建立真实账本或操作服务器。对真实连续返回中非预期用量字段应停止并审查，不凭猜测兼容。
