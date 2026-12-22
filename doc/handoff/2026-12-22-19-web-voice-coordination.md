# 2026-12-22 · 第四阶段浏览器语音与 Live2D 本机预览

状态：已完成

## 任务与基线

- Dot，feat/plan-history@ba7fe80，保留[第三阶段本机成果](2026-12-22-14-pc-compute-coordination.md)。沿用用户要求，四路免费原生 GPT-6.2 Astra Ultra。仅合成资料、回环和隔离库；不开放外网，不接真实用户数据，不提交与发布。

## 改动与决定

- #20 合成器提供独立 voice 模块：mock 可验时序但明确是演示音；F1 只用已装本机资源，不下载。安全双语句组、逐段 PCM/WAV、有界队列与取消，语音不写入历史。
- #21 web 集成拥有 web.py、web_lan.py 和服务端门禁测试；#22 浏览器拥有 clients/web/ 与独立角色页；#23 实际回环验收和说明。接口变动及时同步到本条及各路。
- 默认不开语音，显式 --voice mock|f1 仅对当前节点；浏览器固定向当前所连节点请求，默认云页面就用云节点的合成器，模型仍可在电脑。仅供本机的角色资源另行显式允许；保持旧客户端与默认入口。
- 浏览器合同：GET /api/voice → {backend:"off"|"mock"|"f1", node:"local"|"cloud"|"pc", avatar:boolean}。POST /api/voice/start {message_id} 由服务查可见且有效的 assistant 文本，单浏览器授权新播放，返回 {ticket,part_count}。POST /api/voice/next {ticket,index} → {status:"waiting"|"ready"|"done", ja?,zh?,wav?}；wav 为有界 WAV base64。客户端只按从 0 起的顺序取，当前片排空后 POST /api/voice/ack {ticket,index}；POST /api/voice/stop {ticket} 即撤下代次。均同源鉴权。以实际实现修订，禁止原始文本/音频经同步、日志或任意 URL。
- 播放 user gesture 才开始，Esc、撤权、切页、失联及时停止。另一会话默认不能静默接管；W7 正式跨端、移动漫游与独立云仍不冒充通过。用人能识别的字幕，演示音标注非真人听感。
- Live2D 只在私用回环、显式开启、已核验本机资源且浏览器取得可选模块时启动；不分发模型或开公网。优先验证以实际输出 PCM 的音量驱动独占张嘴。未具备资源时文字和播放可独立使用。

## 验证与限制

- 四路均完成：[合成器](2026-12-22-20-web-voice-synth.md) 专项 11/11、算力回归 13/13、真实 F1 经回环 CLI 纯内存首 WAV 约 1.38 秒可取；[服务](2026-12-22-21-web-voice-service.md) 6/6 加 20/20；[Edge/角色](2026-12-22-22-web-voice-ui.md) 合成音有口型，Esc 归零；[双端集成](2026-12-22-23-web-voice-integration.md) 连续 4/4，通过云默认语音、断云独立合成与失败保留文字。
- 整仓 889 项，888 通过、1 平台用例跳过，日志 build/phase4-acceptance/unittest.log。373 份文档与 66 项决策检查通过。真实 F1 WAV 和隔离 Edge 无声软件接收是不同证据，均不代表实际扬声器、真机或独立云。

## 断点与下一步

- 完成第四阶段本机预览，下一轮在本机实现同节点显式交接，真实跨设备与部署仍另行授权。
