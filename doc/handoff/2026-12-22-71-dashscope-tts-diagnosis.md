# 2026-12-22 · 百炼首次语音失败离线诊断

状态：已完成

## 任务与基线

- Dot 子代理，feat/plan-history@ba7fe80，接手工作区已有 180 条状态，保留所有并行工作，不动冻结运行包、探针账本及 ECS。前序：[单次探针](2026-12-22-69-dashscope-first-probe.md)、[百炼 TTS](2026-12-22-52-dashscope-tts-preflight.md)。
- 主代理提供的真实审计：文字成功；语音端本次 HTTP 200、11 个计费字符、首包 259 ms、供应商耗时 429 ms，探针 610 ms 后报告失败。两次模型调用供应商侧都记录成功。这反对把这次故障归咎于余额、IP 或模型未授权；“11 字符”不是账单实际金额。没有原始响应，不能认定唯一原因。未开启详细日志，未访问账户、密钥、录音或历史返回正文。

## 改动与决定

- 按[百炼 HTTP API](https://help.aliyun.com/zh/model-studio/qwen-tts-api)、[地域域名](https://help.aliyun.com/zh/model-studio/base-url)和[系统音色表](https://help.aliyun.com/zh/model-studio/qwen-tts-voice-list)核对，放行的北京专属 HTTPS 原生路径、模型、兼容日语的 Maia 音色及日语输入、流式请求头均一致，无需更换 OpenAI 路径或解除白名单。
- 逐项对照[官方 Python SDK HTTP TTS 解析实现](https://github.com/dashscope/dashscope-sdk-python/blob/main/dashscope/resources/audio/http_tts.py)：SDK 处理帧级 status，中间帧允许没有 finish_reason，部分服务末帧只有完整 JSON、没有额外空白行。项目旧测试全部显式填字段并留空行，未覆盖这三类。兼容格式还参考了[事件流标准](https://html.spec.whatwg.org/multipage/server-sent-events.html)。并未观察真实响应具有其中任一特征，也没有跟随结果 URL。
- 阶段一：Python -I -B -S 独立校验并从 #56 原 ZIP 导入原解码器，构造相同两帧正例；基准得到 48 字节 WAV，三个单一变体分别报 ValueError、KeyError、ValueError。证明是代码实缺，不代表全部归因为一个变体。
- 阶段二：仅修改开发版 amadeus/web_dashscope_tts.py、amadeus/web_cloud_tts.py 与 tests/test_web_dashscope_tts.py。支持帧级 200、中间无终止字段和完整 stop 帧在 EOF；支持标准 BOM/三类换行。必须有明确 stop、合格 Base64、正确长度/对齐且非空的本次内联 PCM。载荷截断、多余帧、显式失败、不成功状态、无音频或仅临时 URL 均不播放。限长、超时、单请求、无自动重试/下载均保留。
- 阶段三：新后端构造选项 diagnostics=True（默认 False）仅在收到 HTTP 后向该请求的异常附带已知 HTTP 状态或 None，以及固定 LOCAL_* 或[白名单厂商码](https://help.aliyun.com/zh/model-studio/error-code/)。HTTP 200 下也区分媒体类型、帧结构、缺 stop、无有效音频等情况；小型错误 JSON 读取上限 4096 字节，禁止解压、重定向和大体积错误体。不保留/输出 message、Request ID、密钥、URL、返回文本、音频或响应头；普通 VoiceTicket 继续只报 voice_failed。诊断必须单笔显式开启，不引入任何额外 API 请求。
- 已通知 #72 定版 UTF-8 无 BOM/LF 源文件摘要：amadeus/web_cloud_tts.py SHA-256 6b983bf8be7e81dc09f32801ba9d110462ae734605a160b2b37c3aad15a35430；amadeus/web_dashscope_tts.py SHA-256 8198676a82506fc557fce526b62a91ab1568e12616065bd083f93eff3a8426e9。回退：继续使用原冻结物或禁用云语音。无暂存、提交、发布或部署。

## 验证与限制

- `python -B -X utf8 -m unittest tests.test_web_dashscope_tts tests.test_web_cloud_tts tests.test_dashscope_first_probe -q` 定版：Windows 27 项，25 通过、2 个 Linux 专项跳过（7.43s）；WSL Ubuntu 26.04 27/27（2.58s）。真实回环 TLS 及合成 SSE/WAV，源码正常发送合同、拒绝未知信任，诊断中即使伪造私密字段也只暴露限定状态/代码；不得据此宣称真实 API 或音质已修复。
- `python -B -X utf8 tools/check_docs.py` 437 文档/66 决策通过；Git diff 空白与暂存区检查通过。#56 运行包仍为 816106f08da15cbaebafdf31f20252f43295291e11202c1d134aa2890721f3fe；#60 部署、首验探针和已用账本未触碰。

## 断点与下一步

- 本轮仅离线诊断；现场请求不能回放、真实原因不能追溯。本次服务器成功不等于客户端已经收到可播放音频。待 #72 独立完成合成复验后，只有用户重新授权时可进行一次独立日语合成，不再调用文字模型，不解锁旧账本。不要求充值、换 Key、开启原始日志或提供供应商返回体。
