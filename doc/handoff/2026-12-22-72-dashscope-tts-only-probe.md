# 2026-12-22 · 百炼语音单次复验候选

状态：已完成

## 任务与基线

- Dot 子代理，feat/plan-history@ba7fe80，承接 [#70 真实供应商首验](2026-12-22-70-bailian-console-preparation.md) 及 [#71 离线解析诊断](2026-12-22-71-dashscope-tts-diagnosis.md)；原文字成功、供应商语音记录为 HTTP 200 但客户端失败。原批准不含第二次调用。
- 只制作离线候选及测试，不读取真实 Key 或账户、不重试、不部署、不改 ECS60 与 #69 的文件/账本，保留工作区既有多路修改。

## 改动与决定

- 新增[仅语音候选](../../tools/dashscope_tts_recheck.py)、[可复现构建器](../../tools/build_dashscope_tts_recheck.py)、tests/test_dashscope_tts_recheck.py 及[操作员手册](../百炼语音单次复验.md)。不改变正式入口、冻结包或已运行的 #69。
- 交付单个可执行 .pyz，仅三项：入口和两个 #71 通过独立核对、LF 规范化并锁 SHA 的语音模块。固定 SHA 的 ECS60 ZIP 提供其他依赖；只给这两个指定模块注册内存加载器，拒绝未知成员、伪造内容、重复入口、错误基包或已加载其他 Amadeus。运行前另核整个 .pyz 外部 SHA。候选不写 .pyc、不写安装目录、不开服务。
- 新的操作员独占 0700 目录、一次性排他账本；不用/不清理 #69 账本。在请求发出前持久预留 1 个 TTS，失败、取消、再次启动均不允许补试。仅生产北京域名、qwen3-tts-flash/Maia、固定一句日语，不发文字生成，不取返回 URL、不保存音频。真实请求要另获用户批准并在私有不可回显 TTY 输入 Key；环境、脚本、聊天内均不读。输出仅状态、时间和有效 PCM 帧数，或经过二次枚举过滤的诊断。权限/金额控制仍以账号为准。

## 验证与限制

- `python -B -X utf8 -m tools.build_dashscope_tts_recheck` Windows 和 Ubuntu WSL 均生成相同 28,958 B、SHA-256 `3733eb7b39072e1756846c95cd8726cfcdbd0fbfedf57af25628fac2181775e0`，随后独立 Get-FileHash 一致。文件 `build/tts-only-recheck/3733eb7b39072e17/Amadeus-TTS72-Once.pyz`。实际运行空参数获得 dry_run/requestsSent=0。
- `python -B -X utf8 -m unittest -q tests.test_dashscope_tts_recheck` Windows 10 项（4 通过，6 个 Linux 特定入口/目录用例跳过）；Ubuntu WSL 全部 10/10（1.825s）。WSL 实际隔离解释器执行封包入口、冻结 ZIP＋两个封存模块，模拟合法 HTTP 200 的 status 字段、中间无 finish_reason、EOF 终帧得到 2 PCM 帧；合成 200 缺终帧报 LOCAL_SSE_INCOMPLETE，403 白名单只出 AccessDenied，未知供应商文字降为 LOCAL_HTTP_ERROR；均只尝试一次 TTS、无文字、随即复跑拒绝。错误基包、增删文件、篡改内容、非私有目录、旧账本拒绝，离线自检无需凭据。没有使用真实 Key 或录音，没有执行真实供应商请求。首次真实故障原因未证实。
- `python -B -X utf8 tools/check_docs.py` 438 份文档、66 决策、链接与 JSON 通过，git diff --check / --cached --check 通过（既有换行提示）。整仓由根统一，不在本轮增量报告中声称已跑。

## 断点与下一步

- 开发及离线验证完成；无运行中子进程、未从本任务部署，也没有产生外部推理请求或费用。操作者若另外获准，只上传本轮受信小包、核对散列，先 dry_run / --check-runtime，再按手册操作；真实验收、听感、费用和公网运行未验证。移交根按用户最新授权处理。
