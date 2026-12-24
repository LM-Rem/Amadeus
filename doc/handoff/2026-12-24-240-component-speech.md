# 2026-12-24 · 来源绑定语音与表现桥接 #240

状态：已完成

## 任务与基线

- Dot 子代理，feat/plan-history，HEAD cb2dc4a，开工193项工作树改动/未跟踪、空暂存区。已读 #232 日用隔离契约、现有 web_voice、PC Bridge、日用前端 voice 协议。#241 子代理独占日用适配，本轮不改其文件、原共享 clients/live_ui 或 #231 冻结产物。
- 新独立来源绑定语音模块，默认关闭，仅普通本机/可信 PC 节点。真实 TTS、模型、音频设备、API、现网均不调用，不生成音乐。新增验证用已有 PCM WAV 封包器和固定静音帧；旧 web_voice 的既有合成测试照常回归。

## 改动与决定

- 新增 amadeus/web_component_speech.py、tests/test_web_component_speech240.py。ComponentSpeech(store,backend=None,enabled=False)，仅明确的既有本机 F1VoiceBackend、MockVoiceBackend 或 ComponentPCVoice 可用，云端付费 backend 不可配置。绑定可信 host 从已提交原生答复收到的精确 assistant Ref、服务端 opaque owner/turn（均不接客户端任意来源）、双语 prepare 分段、时限及独立动作白名单。最多8所有者、每所有者会话512已见 turn、TTL 180 秒；只存 ephemeral 分段/措辞及一次性状态，无声波持久化、无记忆写入。
- bind(owner,turn,assistant_ref,access,face=...,motion=...) 仅可信 host 在真实普通提交后；show(owner,turn,access) 为旧日用 /api/current76/show 的 done、parts[{ja,zh,used}]、meta；speak(owner,turn,index,consent,access) 返回严格校验的 mono PCM WAV，发送前一次性标记 issued，已交付标记 used；每段最多请求一次，手动选段仍兼容，自动顺序和最多下一段预取由既有前端控制；无自动重试、无音频缓存或相同已停止 turn 自动重启。stop(owner,turn)、sweep(live_owners)、clear。普通 host 必须从认证会话构造 LocalAccess 并绑定其当前普通 epoch，private/注销/新答复均取消；禁止将 owner、voice、face/motion、source Ref 从请求 JSON 接入。
- 真正合成时不持服务全局身份锁；前后短持 guard + 精确账本读取；仅在途期间 watcher 每约50ms复核已知来源、权限、当前 turn 和有效期，发现撤回即取消。故意不理 cancel 的晚结果也不返还；已发往已授权本机 worker 或已听到的内容不能事后撤回。新日用服务 WAV 响应前再查验同一 turn，浏览器播放前和播放中重核；客户端断网主动停播。关闭/停止后需新的有效 turn，不能用旧 token 自动重播或重现动作。
- 旧 PCBridgeHub 的 TTS 任务没有绑定 worker 实例，本轮新增 ComponentVoiceHub 子类，在 replacement 对端能领取/完成旧语音任务前撤销，复用旧 tts worker 消息/WAV 格式；ComponentPCVoice 仅接受该子类、明确广告中的本机 voice。旧 hub/线上行为不修改。
- PresentationMailbox 的 turn(op) 包裹可信 generation、take(store,assistantRef) 验证同一 op 与真实提交原文 SHA 后一次性释放表达和动作，默认未知值分别 neutral/none，失败或取消没有可用收据。ComponentPresentedLoopbackModel/ComponentPresentedBridgeModel 复用既有真实权重审阅和单次模型调用、保留原两项表现输出；未把模型动作当用户事实，未持久化 pose。没有真实模型调用。
- patch_live_js(raw) 为 #241 隔离候选提供同一旧日用语法的显式 /api/current76/stop（Esc/停止/关闭自动播放/私密切换/新问/离开等）、新/缓存/预取 WAV 播放前核对，以及活动播放短时复查（450ms 间隔、1500ms 失败限，非硬实时撤回保证）。保留内部 start/reset/正常结尾、分段字幕及原姿态独立释放，原共享资产完全不改。该候选不替代旧 /api/compute 通道；现采用真实日用前端已有 /api/current76/{show,speak,stop} 契约。页面呈现、实际设备听感仍待 #241/真实用户授权后验。

## 验证与限制

- Windows/WSL 各34/34：本轮8项真实来源和网络测试，联合既有 #238 可信 PC、web_voice、#218 普通组件生成。实际临时 TLS 请求三段逐条返回 audio/wav（mono PCM16，16000Hz，每段160帧固定静音），每段请求一次，日本原句与中文字幕一一对齐，仅日文传给 voice；不同所有者/客户端注入来源拒绝。在途显式stop及从另一 SQLite 节点撤回祖先实际同步后 watcher 取消，故意继续返回的晚WAV、重新申请同一已停 handle、旧 face/motion 展示均拒；private/epoch/logout、老 handle 不误停新 turn 验证。
- 模拟可信 PC wrapper 实际加入 worker job，replacement instance 不能领取旧语音；同一新 worker 返回合法 PCM 验证成功。桥接假模型真实提交 native ledger，实际对应 op metadata face/motion 两条独立值一次性获得；错误 op、重复取值、来源已撤回拒绝。旧共享 JS 先后字节相同，隔离补丁输出经 Windows Node --check；语法测试不等于真实浏览器音频行为或真机延迟。
- 命令：python -B -X utf8 -m unittest -q tests.test_web_component_speech240 tests.test_web_component_bridge_model238 tests.test_web_voice tests.test_web_component_evidence_reply218。真实TTS/LLM/音频设备、线上服务或外部付费请求 0。整仓及 #241 整合验收由主控统筹。

## 断点与下一步

- #241 子代理已收到 controller、ComponentVoiceHub、presented model 与 JS 补丁接口。整合到新候选时普通 turn 的实际来源从 host 提交 receipt 绑定，private 保持禁用，scope 只从可信会话导出；speak 耗时不得持全局身份锁，回包前再查。旧 #231 frozen 保留。
- 如未来希望 Esc 后手动重播，需另设计显式新播放 epoch 和实时来源复核，不可复用已停止 handle；本轮旧缓存与迟到回包从未恢复。
