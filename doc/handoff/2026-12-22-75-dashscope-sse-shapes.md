# 2026-12-22 · 百炼 HTTP 200 语音帧兼容与最小诊断

状态：已完成

## 任务与基线

- Dot 子代理，feat/plan-history@ba7fe80。接手 193 条工作区状态，保留其他代理改动；参见[上次唯一现场复验](2026-12-22-74-dashscope-tts-live-recheck.md)、[兼容预检](2026-12-22-71-dashscope-tts-diagnosis.md)。不改冻结 #72 或 ECS、首验与复验账本。
- 已知 #74 真实结果 HTTP 200、LOCAL_SSE_SHAPE，497ms。只能确定符合该错误某一分支，并不能恢复真实响应。本轮不访问用户账号、Key、原始请求/回包、模型，不做真实供应商调用。

## 改动与决定

- **直接证据**：[官方 SDK 固定版本测试，154–245 行](https://github.com/dashscope/dashscope-sdk-python/blob/81f0f8d0a749056a7ca51337bc32f2eaf3d3bdc8/tests/test_audio_tts_http.py#L154-L245) 的模型列表确实含 qwen3-tts-flash，预设的成功顺序是句子开始（只有元数据、没有 audio）、句子合成（内联音频）、结束（stop、附临时地址）。这不是从实时 WebSocket 或新版 Qwen-Audio 模型套推。此为官方合成测试形态，并非实际用户数据包。 [HTTP API](https://help.aliyun.com/zh/model-studio/qwen-tts-api) 所列结尾音频字段为空是常见形态。
- [同一固定版本解析器](https://github.com/dashscope/dashscope-sdk-python/blob/81f0f8d0a749056a7ca51337bc32f2eaf3d3bdc8/dashscope/resources/audio/http_tts.py#L102-L156) 只特别标记 error 事件，忽略普通事件名称语义；对 status 值去两侧空白。[块解码](https://github.com/dashscope/dashscope-sdk-python/blob/81f0f8d0a749056a7ca51337bc32f2eaf3d3bdc8/dashscope/resources/audio/http_tts.py#L311-L349) 分开处理 data 与终止原因。这支持可重现的边界修复，并不证明本次是 task-generated 事件或最后一帧夹带声音。
- **修复前独立复现**：隔离 Python -I -B -S 禁止 DNS/连接，核对旧 #72 外包 SHA 3733eb7b39072e1756846c95cd8726cfcdbd0fbfedf57af25628fac2181775e0，走其 load_runtime 校验并导入原 #56 + 两份封存代码。合成基准两帧成功（48B WAV）；加官方句子开始元数据帧 → 同一 LOCAL_SSE_SHAPE；自定义非错误事件名也会触发该码。把有效 PCM 和 stop 放同一帧则是 **LOCAL_AUDIO 而不是现场的码**，不能用该变体解释本次记录。
- **修复后**：开发版 amadeus/web_dashscope_tts.py 区分进度元数据、有效音频、终止与错误；元数据不会当作音频或完成。兼容普通事件名、status 空白、末帧音频或仅含 stop；完成仍必须有未截断的有效 Base64、非零且偶数字节的限长内联 PCM、显式 stop。明确错误、失败状态、额外帧、缺 stop、空音频与只有 URL 的流均失败。未加入下载、重试、回退或重置配额。新源码 SHA-256 b95d40722f0377faf3b9aca1896ced3b62ced6cbf5236b8114a77ba9b50b6f4d（UTF-8 LF）。通用传输 amadeus/web_cloud_tts.py 保持 6b983bf8be7e81dc09f32801ba9d110462ae734605a160b2b37c3aad15a35430；旧包不动。
- **诊断**：只新增 12 个固定 LOCAL_SSE_* 类别，可分辨 JSON、外层/output/audio/data 类型、声明的音频片段为空、意外终止原因、状态语法、帧冲突、大小限制、stop 后有内容、非本协议的结束标记。仍只返回固定错误码和安全 HTTP 状态，不返回动态事件名、字段名/值、标识、URL、音频或正文，不增加记录。#78 已获源码摘要和白名单，可离线制作独立候选。无自动部署、提交或推送。

## 验证与限制

- `python -B -X utf8 -m unittest tests.test_web_dashscope_tts tests.test_web_cloud_tts tests.test_dashscope_first_probe -q`：Windows 29 项，27 通过、2 个 Linux 特定用例跳过（7.48 秒）；Ubuntu WSL 同命令换 python3，29/29（2.40 秒）。Windows/WSL 的真实回环 HTTPS 都通过官方三帧合成结构（HTTP 分块切割），核对输出与预期 PCM 完全一致，只发送一次。12 个错误类别各用包含敏感哨兵的合成响应，经公开 synthesize 入口验证只返回固定标量、不含哨兵。
- 本轮外部操作仅公开只读浏览官方文档和 GitHub 源码；没付费请求、持久日志、临时签名 URL 取回、声卡或个人声音，不改变任何限次。已知能够解释现象的缺陷；历史包未保留，真实帧是否命中该缺陷仍不确定，不能报告线上语音已经可用。本轮不声称整仓已通过，整仓由主代理统一安排。

## 断点与下一步

- 代码与本地回归定版；#78 独立构建下一份候选并处理 #72 原包可复现，根统筹正式集成。未留下远程进程、没有待用户操作。线上验收须重新取得明确单次授权，本轮不要求用户再试。
