# 2026-12-22 · 百炼语音单次真实复验

状态：已完成

## 任务与基线

- Dot，feat/plan-history@ba7fe80；承接[#70 初次真实首验](2026-12-22-70-bailian-console-preparation.md)、[#71 修复](2026-12-22-71-dashscope-tts-diagnosis.md)、[#72 单次包](2026-12-22-72-dashscope-tts-only-probe.md)。初次文字成功，TTS 服务端审计 HTTP200、首包259ms、总429ms、11计费字符，但客户端未通过音频解析。#71 复现三种合法 SSE 被拒并修复；不将离线复现等同真实故障原因。用户 14:58 明确批准再试仅一次固定短日语 TTS，同一专用 Key 和 1 元月预算，不重复文字、不充值、不自动重试。

## 改动与决定

- 固定 28,958 B 便携包 `build/tts-only-recheck/3733eb7b39072e17/Amadeus-TTS72-Once.pyz`，SHA256 `3733eb7b39072e1756846c95cd8726cfcdbd0fbfedf57af25628fac2181775e0`。通过 Workbench 原免密授权登录同一 ECS 后上传至 /tmp，独立 root 0700 目录 `/root/amadeus-tts72.DY5EDi`，系统 `sha256sum -c` 返回 OK。远端 `dry_run` 和 `runtime_ok` 均 requestsSent=0。独立新目录 `/var/lib/amadeus-tts-probe72` 0700 仅本轮使用，不触碰初次 attempt69、ECS60 或原服务。

## 验证与限制

- 参考子代理：WSL 10/10、Windows 4通过6Linux限定跳过；真实试验前哈希与离线导入验证通过。已启动 `--run-tts-once --workspace llm-l4xlr84b4s1t89zp`，显示隐密输入提示，交还用户。未观察输入、不读或保存 Key，没有由 Dot 发出真实请求。只允许本次 qwen3-tts-flash Maia 预置音色「こんにちは。」一次，不调用文字、无音频文件保留。

## 断点与下一步

- 用户亲自在隐藏提示输入 Key，回传安全状态（tts_ok/tts_failed、耗时、PCM帧或固定错误分类）。若失败，不重置账本、不再次请求，先根据安全诊断判断。真实公网应用与费用常驻另验。

## 用户真实复验结果

- 15:03 用户回传 `{"status":"tts_failed","elapsedMs":497,"code":"LOCAL_SSE_SHAPE","httpStatus":200}`。唯一批准的复验已经消耗；未获得可播放 PCM，不能宣称 TTS 已通过。HTTP 已成功，客户端 SSE 形态检查未通过；原始帧没有保留，无法断言具体字段。禁止再次真实请求或重置账本。#75 继续离线核对官方协议与 SDK，并加入细粒度脱敏形态诊断；#76 独立开发语音显式授权流程，#77 继续本机体验。

## 后续本机修复与综合验证

- [#75](2026-12-22-75-dashscope-sse-shapes.md) 官方 SDK 在 qwen3-tts-flash 测试中含无 audio 的 sentence-begin 元数据帧，旧封装精确复现 LOCAL_SSE_SHAPE；修复后真实回环 HTTPS 字节一致，Windows 27 通过 2 跳过、WSL 29/29。真实请求未保存帧，不能断言当时的具体结构。
- [#78](2026-12-22-78-dashscope-tts-shape-probe.md) 新候选仅在本机封存，未上传；旧包可逐字节重建，WSL 新旧封装合计 16/16。
- [#76](2026-12-22-76-current-speech-consent.md) 当前回复逐段确认、Esc 停止、跨会话拒绝、撤权迟到音频丢弃，真实 Edge 模拟语音、Windows 3/3、WSL 联合 7/7。[#77](2026-12-22-77-studio-mobile-navigation.md) 窄屏快捷定位真实 Edge 320/360px 通过。
- 主代理 15:13 左右运行 `python -B -X utf8 -m unittest discover -s tests -q`，1086 项共 236.310 秒，1066 通过、20 跳过，无失败；含 #75—78 已定版源码，不含开发中的 #79 运维候选。`python -B -X utf8 tools/check_docs.py` 446 文档、66 决策、链接和 JSON 通过。未检测声学首音、实体手机、真实云端 TTS 或公网环境。
- [#79](2026-12-22-79-daily-service-candidate.md) 继续整合本机可复核日用部署候选，仍无真实第三次请求授权。
