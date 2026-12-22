# 2026-12-22 · 百炼语音修复槽单次真实复验

状态：已完成

## 任务与基线

- Dot，feat/plan-history@ba7fe80，承接 [#74 上次真实复验](2026-12-22-74-dashscope-tts-live-recheck.md)、[#75 官方三帧修复](2026-12-22-75-dashscope-sse-shapes.md)、[#78 便携包](2026-12-22-78-dashscope-tts-shape-probe.md)。用户 15:34 明确授权仅新修复包单次 TTS：固定「こんにちは。」、同一专用 Key 和既有 1 元月预算；不重复文字、不充值、不自动重试。不是启用真实日用云服务授权。

## 改动与决定

- 本机 SHA 校验成功：`build/tts-shape-recheck/db12d50af4fa6d9f/Amadeus-TTS78-Once.pyz`，30690 B，SHA256 `db12d50af4fa6d9f6f28052a854c0428ab67cabf333d2076ebb8fd703b3657fb`。只上传此包，服务器独立核对且运行零请求预检；使用独立目录 `/var/lib/amadeus-tts-probe78`，严禁清空 #69/#72 账本。密钥由用户在隐藏输入中亲自提供，不读、不存、不回显。

## 验证与限制

- 等待服务商单次真实状态。通过须有有效非空 PCM；不等同实际听音、真实 Kurisu 音色或长期费用验收。

## 断点与下一步

- Workbench 独立上传、预检后交给用户输入。

## 服务器预检（15:36 UTC+8）

- 既有 Workbench 原实例 /tmp 上传成功；复制至 root 独立0700目录 `/root/amadeus-tts83.WQXZb6`，文件 0600，远端 SHA OK。`dry_run` 和 `runtime_ok` 均 requestsSent=0，独立 `/var/lib/amadeus-tts-probe78` 创建成功。不改先前账本或 ECS79/81 服务。真实入口已显示 `Dedicated Beijing API key (hidden):`，停止观察与控制。等用户在隐藏提示亲自输入同一专用 Key，回传固定状态；允许一条，不追加。未由 Dot 发出真实请求。

## 真实成功结果（15:40 UTC+8）

- 用户在隐藏提示亲自完成唯一批准调用，回传 `{"status":"tts_ok","elapsedMs":1305,"pcmFrames":126742}`。固定北京 qwen3-tts-flash / Maia / Japanese 流式请求，修复包成功得到非空、有结束标记、有效 Base64 解码且经 WAV 校验的 24 kHz 单声道 PCM 126742 帧，时长约 5.281 秒；请求整个耗时 1.305 秒，非真实扬声器首音。此前文字 qwen-flash 单次 587ms 成功，至此两供应商接口基础真实调用均通过。
- 只保留状态行、不保留真实音频或 Key。并未听音，不证明原作角色音色、音质、实时交互或公网服务；本次授权已用尽，不复用/删除账本或未经新授权重复。实际费用按专用 Key 记录核对，不主张免费或硬限额。ECS79/81 仍停机，未安装真实 Key/供应商配置。
- 下一阶段：离线把验证过的供应商接入同一应用逐段明确授权和费用门禁；默认仍离线模拟，持续真实调用与公网另行用户授权。

## 日用集成阶段（16:01 UTC+8）

- [#84](2026-12-22-84-daily-speech-gate.md)、[#89](2026-12-22-89-metered-speech.md) 接入同一当前回答页面，真实适配器走离线合成回包，逐段确认与 Esc；软预算只认本次最终有效计量，不自动重传。#89 Windows25/25、WSL23/23。[#86](2026-12-22-86-daily-local-avatar.md) 同页本机角色隔离、真实 Edge 33件指纹验证、口型/害羞/停播/撤权，短暂断线复用；角色私有 .av86 在 assets，绝不纳包或上传。
- [#87](2026-12-22-87-daily-soft-budget.md) 日用软预算1/5/10元档和独立 AMS1 计次/计量，双平台10/10；缺回执或异常停止下一笔，金额仍非供应商硬上限，实际启用需新授权。[#88](2026-12-22-88-daily-cost-floor.md) 五库停机备份、版本和费用检查点，WSL 5/5，相关联测24/24。
- [#85](2026-12-22-85-daily-provider-profile.md) 完成统一离线包 `build/daily-service85/bbc07503d64836d6/Amadeus-Daily85-Offline.zip`，899776B，外 SHA `bbc07503d64836d60db04c02d8820ef4e70761a12568493e03c7efc0b6574acc`，WSL 7/7、两平台字节相同，未部署。整仓 Windows `python -B -X utf8 -m unittest discover -s tests -q` 1137 项，1102 通过、35 跳过，218.333秒，无失败。涵盖到 #89 源冻结；新研究、迁移尚未纳入该证据。
- 官方 [下线计划](https://help.aliyun.com/zh/model-studio/model-depreciation) 明确 2027-03-01（实际为准）计划下线 qwen-flash、qwen3-tts-flash，2026-12-30 停止新购。旧测试结论仍有效，但不应把旧接口做长期默认；用户已告知，#90/#92/#93/#94 先准备新模型离线迁移，绝无实际新模型调用授权。#91 继续为用户的流畅交流研制本轮整体确认后的播放队列，保持 #85 冻结及逐段默认。
