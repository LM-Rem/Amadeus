# 云端 API 回环候选（隔离预览）

目标是在无 GPU 的独立 ECS 上以外部 API 提供文字及语音，同时保留已有本机 Ollama / F1 和模拟路径。本页只描述新候选，当前未批准实际服务商、费用或外网入站。

## 显式启用

源码入口 `python -B -X utf8 -m amadeus.web_api_preview --help`。它只接受本机 HTTPS 回环，必须使用不同于原 W1/W6/AMH1 的新 AMA1 隔离库与独立登录口令。没有公共监听、节点同步、角色资源或自动选择模型。不可发布或将该候选反向代理对外。

|服务端配置|说明|
|---|---|
|`AMADEUS_API_PREVIEW_PASSWORD`|与现有候选/本机口令及同步令牌不同的独立口令|
|`AMADEUS_LLM_ENABLED=1`、`AMADEUS_LLM_ENDPOINT`、`AMADEUS_LLM_MODEL`、`AMADEUS_LLM_API_KEY`、`AMADEUS_LLM_MAX_REQUESTS`|明确允许一次运行的文字请求次数；仅 `--text-api` 才加载这些变量|
|`AMADEUS_TTS_ENABLED=1`、`AMADEUS_TTS_ENDPOINT`、`AMADEUS_TTS_MODEL`、`AMADEUS_TTS_VOICE`、`AMADEUS_TTS_API_KEY`、`AMADEUS_TTS_MAX_REQUESTS`|明确允许一次运行的语音**片段请求次数**；仅 `--tts-api` 才加载|

地址是运维者事先确认的 HTTPS 供应商完整路由（文字 `/chat/completions`，音频 `/audio/speech`）；无任意浏览器地址、查询参数、跳转与内置服务商。口令/密钥仅由设备所有者在服务器私密配置中注入，不进入仓库、命令行参数、聊天或诊断输出。拒绝重复或超量请求；实例进程重启会重置次数，**绝非金融硬限额**。开通前仍必须有供应商侧预算、数据处理范围及费用上限的单独明确授权。不要尝试实际配置以测试未知供应商。

```text
python -B -X utf8 -m amadeus.web_api_preview --db <新合成库> --cert <回环证书.pem> --key <私钥.pem> --text-api --tts-api
```

以上是完成授权后供运维者执行的参数形式，不是当前执行指令。若只选其中一种 API，另一种使用明确标注的合成模型或合成音，绝不自动转为付费路径。后台目录只代表已配置，不探测供应商在线状态；只有实际用户提交/朗读明确发生后才调用。当前文字仅提交本轮输入与最小双语格式要求，不发送长期记忆，语音仅提交已接受日语片段，不发送中文或录音。外部 API 不保证能复现用户已有 Kurisu 权重；需另行选定支持的音色并听测。

## 本地验证

`python -B -X utf8 -m unittest tests.test_web_api_preview tests.test_web_cloud_text tests.test_web_cloud_tts -v` 使用合成模型回复及 WAV，不发起真实供应商调用。旧冻结主机 ZIP 与已有默认入口不变。当前预览尚不是日常成品：实际外网 API 的身份/费用/延迟、真实手机及 PC 关机、跨机同库同步与数据迁移全部待验。

[接口合同](API与通信协议.md) · [真实 ECS 回环首验记录](handoff/2026-12-22-41-ecs-loopback.md) · [私域接入方案](独立云私域接入方案.md)
