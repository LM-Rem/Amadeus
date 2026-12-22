# 2026-12-22 · 百炼专用 API Key 与费用保护准备

状态：已完成

## 任务与基线

- Dot，feat/plan-history@ba7fe80；接续 [云模型成本方案](../云端模型成本与上线顺序.md)、[#52 日语 TTS](2026-12-22-52-dashscope-tts-preflight.md)、[#58 文字候选](2026-12-22-58-dashscope-text-profile.md) 与 [#69 单次探针](2026-12-22-69-dashscope-first-probe.md)。用户 14:36 选择现在准备百炼 API；14:39 另明确批准单独 Key、1元/月预算达到即停，短文字与预置语音各一次（预计小于0.01元；实际账单为准）；不充值、不改原 Key，不传真实历史或录音。

## 改动与决定

- 阿里云百炼已登录，北京地域。可见 59 个有免费额度模型；免费页查询 `qwen-flash`、`qwen3-tts-flash` 与 `tts` 未见可用额度，不能假设免费。创建 Key 表单显示余额不足提示。现有其他 Key 保留、不读明文。[官方费用管理](https://help.aliyun.com/zh/model-studio/budget-management)说明达额停用存在延迟，故同步使用本地一次性门禁。控制台旧 DashScope 域名仍可用但处于维护状态，推荐业务空间独立域名。#69 固定使用北京工作空间域名及两个已选模型。
- 表单已预填描述 Amadeus-ECS-API-Trial，默认业务空间（当前账号既有），采用自定义权限、IP 白名单仅 ECS 公网地址、访问模型范围开启且选中 qwen-flash 和 qwen3-tts-flash 共两项；用户 14:43 手动完成创建并关闭明文窗口；根确认描述及脱敏 Key 行，未查看完整密钥。独立预算按 Key 维度设置 1元/月、达到预算立即停、80% 预警，页面提示设置成功且列表显示 1.00、是、80%；旧 Key 未改。

## 验证与限制

- 已通过已登录浏览器读到实际账户配置；用户手动创建专用 Key；根设置/核验其额度，未更改原 Key，无充值。供给端余额不足可能令首次试用失败，用户未授权充值。已核对非秘密工作空间地址 `llm-l4xlr84b4s1t89zp.cn-beijing.maas.aliyuncs.com`。

- 已完成 #69 模拟验证后在 ECS 独立私有 `/root/amadeus-first-probe69.ED5XLv` 暂存脚本 `dashscope_first_probe.py`，传输组件会话过期改用 SSH 终端压缩字节传输，完整 6334 B、SHA-256 `fb9eda9131cf2743186ac3581c1f75d4cad4ed263f8f80c187c088046a188ac9` 校验后才写文件。远端 `dry_run`、`runtime_ok` 均为 requestsSent=0，独立0700 `/var/lib/amadeus-first-probe69` 新建（不动 ECS60）。ECS60 仍 inactive/MainPID0。
- 已在终端启动固定 `--run-once --workspace llm-l4xlr84b4s1t89zp`，观察 `Dedicated Beijing API key (hidden):` 后交给用户，工具没有读、输入、存储完整 Key，也没有自行提交请求。输入后只尝试文字一次，若成功则语音一次，无自动重试。

## 断点与下一步

- 14:50 用户报告 text_ok 587 ms、tts_failed 610 ms（由用户本人在隐藏提示输入，未观察输入过程）；第一次试验停止。北京百炼模型监控按专用 Key 筛选确认两模型各一次、供应商失败 0。TTS 审计日志 14:49:16，HTTP200，计费字符11，首包259ms、总耗时429ms。供应商显示成功而项目探针解析失败，余额/IP/授权不能解释本次失败；具体返回体未记录，转交 [#71](2026-12-22-71-dashscope-tts-diagnosis.md) 离线诊断。未重试或开启推理日志；不充值、不重建一次性账本。公网和 ECS60 保持停止。
