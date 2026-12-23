# 2026-12-23 · 日用 Web 可撤回的近期画面对照

状态：已完成

## 任务与基线

- Dot 子代理 GPT-6.2 Astra Ultra，feat/plan-history，起始 HEAD 9e25e5d，接续 #113、#120、#124。目标是让一次问答能引用最近画面的实际变化，不引入录像、后台上传与额外模型请求。保留其他代理未提交工作，未提交/推送。

## 改动与决定

1. 核查：现有模型与 PC bridge 使用本轮单张 JPEG，不依赖供应商多图/视频支持；旧附件二次索引只看问句摘要，相同问句不能证明图像归属。
2. `clients/live_ui/visual128.js` 实现显式开启、可撤回的页面内存采样及确认。每秒至多一次，3 张长边≤256 像素候选、9 秒窗口，16×12 RGB 签名。保留静止时段真实时间锚点，避免刚刚变化因去抖漏报。预览以冻结 JPEG 解码至本地 Canvas，原字节用于提交（上限 896 像素、480 KiB）。普通会话关闭对照时仍沿用 #113 单张；私密切换丢弃观察、必须重新开摄像头，不接力之前的画面。
3. `amadeus/web_live_vision_scope.py` 按 owner/op/lane 冻结，普通计算任务发布前绑定内部 job，私密绑定内部 RAM turn。旧文本匹配已移除；超时、取消、退出或撤权清除，领取即销毁存储内引用。由 #124 统一接入真实入口、PC bridge、浏览器和更新清单。
4. 新增 `tests/test_web_live_vision_scope128.py`、`research/clients/web_visual128_sampler.test.mjs`、`research/clients/web_visual128_checks.mjs`、`doc/日用Web近期画面对照.md`。只改专项文件；共享接线与旧测试更新由 #124 完成。没有引入新的持久图像文件和依赖。

## 验证与限制

- Windows 范围存储 8/8。WSL Ubuntu，`python3 -B -X utf8 -m unittest tests.test_web_live_vision_scope128 tests.test_web_daily_live`，20/20（含真实本机 HTTPS、普通 PC bridge 和私密视觉、原有记忆/来源及 successor 合成栈）。
- `node --test research/clients/web_visual128_sampler.test.mjs`，7/7：默认关闭、边界、细微变化、时间和比例不合、撤回、过期、稳定场景转场。不需要摄像设备。
- Windows 临时真实 Edge，`node research/clients/web_live_ui_smoke.mjs --visual128-only`：虚拟 Canvas 红→蓝，观察及预览都没有提交图/问答；确认后源变绿，但真正上传的是所预览原 JPEG（字节指纹相同），合成模型证实收到图；取消留草稿，纯文字无附图，私密切换清缓存，再开摄像头单张发送。外部请求 0、未捕获 JS 异常 0、真实模型请求 0。
- 首轮验收查出并修复了旧模型元数据随 job 完结丢失、测试 lane 指定错误、原截图 blob 预览 CSP 兼容及切模式后发送按钮状态；其中共享改动由 #124 处理。最终结果以上述复测为准。

## 断点与下一步

- 画面差异只是像素提示，不能描述未采样的动作。区域太小或光线抖动可能漏报或误报；网页隐藏后不会维持「近期对照」。不承诺所有远程服务零留存。适用模型仍以其视觉能力为准。
- 未接触真实摄像头/私人数据，未调用收费模型、未上线，未做手机浏览器实际画质或真实模型理解验收。用户愿意时可自行在授权的同一画面里观察/取消，后续 #124 做综合候选打包；这些不阻塞其他离线开发。

