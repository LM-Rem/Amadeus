# 2026-12-24 · 分量日用语音草稿与媒体隔离 #246

状态：已完成

## 任务与基线

承接 #241，feat/plan-history cb2dc4a。先读 AGENTS 和原日用录音、图片/视频协议。保留多代理工作区全部修改；#244 冻结前仅新增独立 adapter，不改其冻结范围。

## 改动与决定

- 新建 `amadeus/web_component_perception.py`：固定本机 SenseVoice 或认证电脑工位 ASR（`ComponentPerceptionHub` 继承 #240，工位更换/能力撤回时禁止新的领取或迟到写回）。PC 原始 PCM 仅在请求/可信执行期间存在；只回可编辑草稿。用户确认的普通文字沿原 #241/新 s5 持久接线。私密/退出/换路由/新普通发送取消在途识别，不生成普通记录；固定本机能力不可用则提示，无云回退。
- 本机视觉严格查 actual resident GGUF digest + vision capability；只在人工确认的单张 JPEG 和当前文字上做无记忆问答，普通及私密图文均 RAM-only、附件30秒、回答最多180秒/下轮移除，不读旧历史、日程或 RAG，不写 s5 任何派生回答、图像或认知，不提供该临时答复语音。上传、消费严格绑定 owner/lane/op/model/权重，过期、取消、重放、换权重或缺确认都拒绝，不能降级成同 op 的普通文字生成。暂无可撤回图片持久原料协议，旧桥 vision 未做同权重证明也拒绝。
- 仅定点修改 #244 已冻结之后的候选 `web_component_daily.py`，默认 `perception_backend=None`；受信宿主传入固定 `ComponentPerception(asr=..., vision=...)`，不能由 HTTP 自选任意 URL/模型/ provider。复用原日用界面及录音、暂停视频、单帧确认、登录/CSRF。浏览器获取麦克风权限仅受 opt-in ASR 控制，摄像头、屏幕共享明确禁用。Chrome canvas 添加 APP/ICC 元数据，候选在确认预览前从新转码的 sRGB JPEG 移除 APP/COM（仅保留规范 JFIF），预览与上传同一编码，服务端仍严格拒超边界、任意元数据或非单张图。默认用户启动器无任何真实模型或媒体访问。

## 验证与限制

- Windows/WSL 均30/30：`python -B -X utf8 -m unittest tests.test_web_component_perception246 tests.test_web_component_daily_compute241 tests.test_web_component_daily232 tests.test_web_component_speech240 -q`；含 #246 11项（7 独立 +4 实际日用 HTTPS）：无授权 PCM 拒绝、960000 字节请求上限、桥换实例与许可消失、原话草稿可编辑、私密迟到拒绝、单张源绑定现场只发当前输入、换权重/过期和重放拒绝、跨会话拒绝、取消元数据阶段迟到不回填。最终浏览器转码补丁后 #246 双平台再次11/11（Win 3.638s / WSL 1.356s）。
- `node research/clients/web_daily_perception246_browser.mjs` Windows 实际 Edge：虚拟麦克风仅从静音 WAV 采样，识别草稿不写库、人工编辑后仅本人文字写库；真实浏览器 PNG/JPEG 本机文件路径和无声 H.264 MP4（红/蓝两帧区域）暂停单帧，预览确认两次各发送一张 JPEG，原始图片/视频、文件名或元数据未上传，图文全部无持久历史，撤销保留草稿，摄像头/屏幕禁用、退出正常。初次图片编码因 Chromium 附加 APP 元数据被严格拒绝，加入候选同一 JPEG 预览前去元数据后实窗全部通过。外部请求0、JS异常0、付费0、真实模型0、真实麦克风0，无原音频生成或用户素材访问。
- 说明更新：[日用网页的组件记忆预览](../日用网页的组件记忆预览.md)。本轮仅合成结果，实际 SenseVoice 词准确率、真实听感、实机实际麦克风、真实车辆/角色图片语义、正式跨物理设备、后台隐藏/网络异常下录麦全面验收及有据图片入库仍未完成。现有浏览器手动录音最长30秒，明确只有退出/模式切换与在途许可失效经过本轮取消验证，不声称所有网络关闭均可撤回已经发送的 PCM。

## 断点与下一步

#246 已完成，#248 获知 Daily 可继续改。主控登记索引、统一回归和候选冻结。#245 持久宿主默认关闭感知；后续可信接入由 #249 配置而非用户接口任意选择。需正式持久图像来源协议才可将图片问答加入终身记忆，独立本机/真实 PC/真实模型需要新授权；#254 下一工作为来源受控表现角色。