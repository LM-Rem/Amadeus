# 2026-12-22 · 下一代北京文字模型的独立协议验收

状态：已完成

## 任务与基线

- 承接 #85/87，基线 feat/plan-history；只使用新文件，不改主服务、旧包、用户工作区或真实供应商配置。核对北京 qwen3.8-flash 的官方迁移、接口与新价卡；本轮无新的在线授权。

## 改动与决定

- 保持明确选择、单次当轮文字、禁止联网搜索、思考及额外工具、拒绝旧收费口径。准备离线门禁与一次回环 TLS 协议测试。

## 验证与限制

- 未执行任何真实推理、密钥访问、计费、部署或新购。官方公共文档不等于本账号权限及实测。

## 断点与下一步

- 下一步不是改个 model 字段直接上云：需要在后续受检版本接好新的服务端显式模型选择、按 #94 的价卡与按模型持久预留/旧账本结转、未决票据冻结、受控出口、确认页和失败反馈，再经独立授权做**一次**当前文本的真实兼容试验。不得在失败时回退并重发到旧模型，也不能依据旧日用授权自动发给新模型。

## 官方证据（2026-12-22，UTC+8）

- [历史模型下线公告](https://www.aliyun.com/notice/118917) 与[模型下线清单](https://help.aliyun.com/zh/model-studio/model-depreciation)确认：旧 qwen-flash、qwen-flash-2025-07-28 及 qwen3-tts-flash 属于该批次。计划 2026-12-30 停止新购，2027-03-01 停止推理，两个日期不是同一件事。此处只评文字；云端语音协议另行处理。
- [北京模型卡](https://help.aliyun.com/zh/model-studio/qwen3-8-flash)给出 qwen3.8-flash 的文本输出、结构化能力、非思考最大输入 991808 tokens，北京普通按量输入/输出分别 0.8/2.7 元每百万 token，命中缓存为 0.1，显式缓存创建为 1.25。这里只用普通当次输入，无显式缓存、Batch、音频、图片、工具或附加搜索；#94 用普通标价保守计算，不把缓存命中又加一次。估值≠实际账单，不混用国际站美元或其他地域价格。
- [兼容 Chat HTTP 接口](https://help.aliyun.com/zh/model-studio/qwen-api-via-openai-chat-completions/)给出北京工作空间域名和 POST 路径、非流式 usage 的 prompt_tokens / completion_tokens / total_tokens、回答及思考合计的 max_completion_tokens，说明实际数可有约 10 tokens 偏差。[思考模型文档](https://help.aliyun.com/zh/model-studio/deep-thinking)说明 3.8 Flash 默认开启思考，与旧 qwen-flash 不同；这里显式关闭。[结构化输出](https://help.aliyun.com/zh/model-studio/qwen-structured-output)规定 JSON 模式及提示要求。需真实回执才能确认账户兼容。

## 交付与证据

- 新文件 `amadeus/web_qwen38_text.py`。显式 model/region/workspace 与一次性同意后，构造固定格式、限长、仅本轮的请求字节；模型ID和区域不做动态路由。无 API Key 参数、无正式出站入口、无自动重试，不读取真实账户设置。回包对照模型、最终 stop、唯一 JSON 键、日中内容和句段、模态/思考/用量；总 token 必须自洽。只读 `review()` 接入 #94；正常收据有标价估算，已计量但截断或超规划时保留金额、暂停且不释放回答。缺回执不得假定零费用。
- Windows 与 WSL2 各 `python -B -X utf8 -m unittest tests.test_web_qwen38_text` **5/5**。验证真实 TLS 请求（本机 127.0.0.1，临时信任仅限测试）、唯一 POST 的路径/头/精确字节、模型拒退、旧价卡拒新请求、合成回执的 #94 新价与超规划/错误语种/缺费用等失败边界。CLI `python -B -m amadeus.web_qwen38_text` 只报未配置、请求数 0。未向供应商发送文字，未观测真实质量/延迟/计费，未替换 #85 发布包，也未把 #94 只读估值冒充正式扣费门禁。
