# 百炼日语语音：供应商与离线接入准备

适用于无 GPU 的个人 ECS。**这是本地候选，不是已经开通的服务。** 不需要为此升级服务器；模型推理由百炼完成。本地微调音色仍由电脑自行合成。以下价格与接口核对日期为 2026-12-22，正式测试时应再核对控制台。

## 先选什么

建议第一轮先用华北 2（北京）的 `qwen3-tts-flash`，用普通测试文本比较两个预置日语音色：**Maia**（较温和）和 **Vivian**（更有棱角）。这是从[官方音色说明](https://help.aliyun.com/zh/model-studio/qwen-tts-voice-list)推得的试听选择，不代表音色相似度或端到端听测。程序还允许 Cherry、Serena、Chelsie。它们都是供应商系统音色，不是红莉栖音色，不用上传参考录音。ECS 所在地域不决定百炼工作空间所属地域；此候选只允许北京服务端点。

[百炼模型价格](https://help.aliyun.com/zh/model-studio/model-pricing)与[该模型详情](https://help.aliyun.com/zh/model-studio/qwen3-tts-flash)：北京非实时版按输入计费，**0.8 元／万计费字符**。不计赠额时，5 万约 4 元、30 万约 24 元；均不含文字模型或 ECS 费用。实际以服务方计量为准，不能把 Python 字符长度或用户输入条数直接当账单。价格页列该模型在北京的 1 万字符限时免费额度；窗口通常为开通／发布／申请通过起较晚之日的 90 天，实际资格与剩余量需查自己的控制台。本轮不假定赠额，也未启用它。实时的 `qwen3-tts-flash-realtime` 是另一接口；北京标价 1 元／万字符，不是本候选验证的路径。

### 为什么不直接用云端红莉栖权重？

[百炼音色复刻](https://help.aliyun.com/zh/model-studio/voice-cloning-user-guide)用参考音频创建供应商音色 ID，再交由支持的目标模型合成；这和把 `assets/Makise_Kurisu_Qwen3_TTS` 的本机权重加载到 API 是不同的。没有在[此合成接口](https://help.aliyun.com/zh/model-studio/qwen-tts-api)看到导入自有模型权重的选项。保留准确的本机音色就选电脑推理；选云端复刻则是另一个服务与试听目标，只可使用有权交给该服务的参考音频。应先确认授权、数据保留、目标模型、费用和是否接受差异；本候选既不上传音频，也不调用复刻 API。

## 可安全运行的本地检查

在项目根目录执行以下命令，仅验证配置形状、估算标价，不读凭据、不探活、不发请求，也不修改系统：

```text
python -B -X utf8 -m amadeus.web_dashscope_tts --workspace ws-rehearsal --voice Maia --billable-characters 50000
```

应看到 `liveVerified=false`、`requestsSent=0`、`estimatedListPriceCNY="4.0"`。示例工作空间是虚构值。即使换成真实 ID 也**不会**检查账号、权限、网络或额度。

## 对接约定

- [官方 HTTP 协议](https://help.aliyun.com/zh/model-studio/qwen-tts-api)：不是已有的通用 `/audio/speech`。服务端对北京工作空间的固定路由发送一个日文片段，显式设 Japanese 与系统音色，要求 SSE 回包；不发翻译、历史、图片或录音。不需要 DashScope SDK 或其他新依赖。
- 候选使用 `amadeus.web_dashscope_tts.DashScopeTTSBackend.from_env(environ)`。仅在所有者明确授权后在服务端选择一次实例：`AMADEUS_TTS_ENABLED=1`、`AMADEUS_TTS_MAX_REQUESTS=1..100`、`AMADEUS_TTS_WORKSPACE`（北京工作空间的单个 DNS 标签）、`AMADEUS_TTS_MODEL=qwen3-tts-flash`、`AMADEUS_TTS_VOICE`（上列五个之一）和 `AMADEUS_TTS_API_KEY`。不要设置通用 `AMADEUS_TTS_ENDPOINT`。不接受用户提供的网址、模型路径或克隆音色 ID。不把密钥给浏览器、聊天、仓库、诊断输出或命令行。
- 复用[通用 TTS 适配器](../amadeus/web_cloud_tts.py)的单请求传输、有限排队（忙即拒绝）、取消、总超时、严格 TLS 与进程内尝试次数。已送出的请求即使取消也可能计费，不重试。**进程内次数不是账户费用硬上限**；上线前需结合统一入口的持久预算及供应商侧可用限制另验。
- 服务端只取 SSE 事件中的 PCM16 字节，要求完整终止、总长度有界，再封为逐句 24 kHz 单声道 WAV。最后附带的临时下载地址一律不访问、不传给用户。不同于供应商的实时双向流，本实现仍要等当前片段完整才能开始播该片段。浏览器停止后废弃迟到结果，不伪造播放完成。
- 当前普通入口保持不变；单给通用 API 使用说明换模型名或 URL 不会启用此适配器。回退为不选择它。供应商权限／免费额度、实际响应格式、跨网延迟、日语发音和音色表现均需后续一次单独授权的低额试听。

## 可复验的验收

```text
python -B -X utf8 -m unittest tests.test_web_dashscope_tts tests.test_web_cloud_tts -v
```

包括一次只走回环的真实 TLS+HTTP 分块+SSE 测试（一次性合成证书）、播放票的启动/读取/确认/打断、次数耗尽后的拒绝、错误类型或截断响应不回放、不跟随文件链接。只说明项目能处理所测的官方协议形状，不证明供应商账户可用。

[前期 API 边界](云端API回环候选.md) · [本轮交接](handoff/2026-12-22-52-dashscope-tts-preflight.md)