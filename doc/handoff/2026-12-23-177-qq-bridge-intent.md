# 2026-12-23 · PC 算力桥 QQ 回答内媒体意图 #177

状态：已完成

## 任务与基线

- Dot 子代理，feat/plan-history，HEAD b8738aa，接续 [#176](2026-12-23-176-qq-daily-main.md)。保留 QQ 未提交代码、文档及其他并行改动。
- 为 QQ 的现有一次本机模型请求增加可选的权限内媒体意图；网页、普通记忆、旧桥不变。不部署、不调用真实模型或 QQ。

## 改动与决定

- `amadeus/qq_intent.py`：`normalize_options`（准确两个字段、最多 32 个短目录 ID，默认关闭）、`parse_action(raw,options)`（只能返回 voice 和 sticker_id）、`extend_prompt`。路径、目标、额外字段和类型混淆不生效；模型绝不授权。没有文件访问或网络操作。
- `amadeus/web_pc_bridge.py`：PCBridgeHub 与 LocalPCExecutor 新增 `run_llm_qq(model,messages,cancel_event,*,qq_options,image_b64=None)`，返回 `(answer,face,motion,action)`。语音/表情从原本一次本机模型调用得出。普通网页/私密 job 不添提示、不返回媒体数据。QQ 专属系统提示使用独立消息副本，原上下文不变。程序不写记忆；调用方只保存双语回答，最终发送仍应重新校验开关与来源。
- wire 仍是 v1 的普通 llm job。新云+旧 PC 可正常收文本而没有自动媒体；新 PC 对未升级云保持原链。模型缺失/错误的可选字段不影响有效双语回答，云侧再验名单和取消；无需重试、第二个模型或任何权限扩大。
- 本分支除已有工作，只新增 QQ 意图模块、独立测试与本记录，修改桥；不提交、不推送。回退通道调用到原 `run_llm_motion` 即可。

## 验证与限制

- Windows 和 WSL Ubuntu：`python -B -X utf8 -m unittest discover -s tests -p test_qq_bridge_intent177.py -q` 各 12/12；含 v1 hub.exchange 派工/回执、真实 PC execute_job、模拟 Ollama HTTP 仅一请求、新旧双方协议、双侧权限再验、取消竞态及无动作回退。
- 同样运行 `test_pc_offline_dialogue.py` 5、`test_pc_local_speech.py` 6、`test_web_voice.py` 11、`test_qq_voice_synthesis174.py` 4，Windows / WSL 各 26/26。`git diff --check -- amadeus/web_pc_bridge.py` 通过。
- 文档检查在并行期间仅报 #177/#178 索引待 #176 统一登记，请集成后重跑。完整仓库回归由主控统一做，避免并发抢占。没有请求真实 QQ、启动 Ollama、合成真实声音、调用付费 API、连接 ECS 或部署；不能由此推断真实模型选择偏好与稳定性。

## 断点与下一步

- 子工作完成；父线 #176 统一登记索引、整合通道与权限，并将 `amadeus/qq_intent.py` 纳入候选包。云/PC 均含新桥且权能开启时才能出现决定；建议用合成 QQ 通道确认合法意图确实变成媒体、普通记忆无控制字段。未获新授权不实发或部署。
