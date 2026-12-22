# 2026-12-22 · 百炼语音帧形态单次候选

状态：已完成

## 任务与基线

- Dot 子代理，feat/plan-history@ba7fe80。承接 [#72 冻结包](2026-12-22-72-dashscope-tts-only-probe.md)、[#74 真机结果](2026-12-22-74-dashscope-tts-live-recheck.md)、[#75 帧兼容](2026-12-22-75-dashscope-sse-shapes.md)。保留现有其他代理工作；首验及二验的授权均用完，本轮不发送第三次请求、不上传、不部署、不操作账号或旧账本。

## 改动与决定

- 先核验已交付 #72 完整包 SHA 并将两个固定语音源码存入 tools/frozen_voice_sources/（UTF-8 LF 的 .py.txt，不能由 Python 误导入）；旧构建器改读这两个固定快照而非正在迭代的源码。#72 产物逐字节仍为原 SHA、28,958 B，不需要历史 build 目录中的 ZIP 来构建。两个试验包共用同一代基础传输，不修改安装目录、旧试验账本或 #72 原入口。
- 新增 tools/build_dashscope_tts_shape_probe.py、tests/test_dashscope_tts_shape_probe.py，并更新[现有手册](../百炼语音单次复验.md)。从独立固定的 #72 入口建立 #78，实质变化只有独立状态目录/账本、加载器标识、#75 解析器摘要与 12 个固定脱敏形态枚举。完全保留无回显 Key、固定专用北京空间/模型/预置音色、仅一句日语、一次持久计次，无重试、无文字调用、无音频文件。仅当前轮获准的两个代码模块可覆盖，其他来自固定 #56 ZIP；拒绝篡改或多余模块。已知 12 个诊断码均为常量，不传出元素值、原帧、URL、ID、音频或正文。
- 经 #75 独立确认后才封存 amadeus/web_dashscope_tts.py 的快照 b95d40722f0377faf3b9aca1896ced3b62ced6cbf5236b8114a77ba9b50b6f4d；基础 amadeus/web_cloud_tts.py 仍为 6b983bf8be7e81dc09f32801ba9d110462ae734605a160b2b37c3aad15a35430。本轮没有变更运行中的任何服务、没有读取账号/真实密钥、真实音频，无费用。

## 验证与限制

- Windows 和 Ubuntu WSL 均以 `python -B -X utf8 -m tools.build_dashscope_tts_shape_probe` 构建相同新包：30,690 B、SHA-256 `db12d50af4fa6d9f6f28052a854c0428ab67cabf333d2076ebb8fd703b3657fb`。另用 Get-FileHash 独立核验一致。直接 `python -I -S -B <包>` 输出 dry_run、0 请求。
- `python -B -X utf8 -m unittest -q tests.test_dashscope_tts_recheck tests.test_dashscope_tts_shape_probe`：WSL 16/16（4.662s）；Windows 7 通过、9 个限 Linux 终端和权限的用例跳过。WSL 以独立隔离 Python 从实际封装入口/模拟网络层验证同一三帧：#72 拒绝 HTTP200/LOCAL_SSE_SHAPE；#78 得到 2 个合成 PCM 帧。纯元数据+stop、坏 JSON、非字符串音频、空音频、stop 后追加、未知 finish_reason 和伪 DONE 均拒绝、只投影白名单分类。每条包含合成随机敏感标记但报告不含这些内容。首次尝试前创建自己的账本，后续启动阻止，验证 text=0、tts=1。额外覆盖空参数、无密钥导入、伪造源码或任意模块拒绝、旧包可复现。
- `python -B -X utf8 tools/check_docs.py` 444 份文档、66 决策、链接与 JSON 通过；git diff --check 和 --cached --check 通过（原有行尾提示）。整仓由根汇总。未进行真实第三次调用、线上账单或音质检验，也不宣称已确认 #74 实际收到哪一种帧。

## 断点与下一步

- 本地产物 `build/tts-shape-recheck/db12d50af4fa6d9f/Amadeus-TTS78-Once.pyz`；此轮开发、编包和模拟验证已结束，无运行中任务。本任务不包含上传、部署或真实请求；**没有第三次授权**。后续如需真实试验，应先由用户另行决定是否值得做，不以复现成功代替现场通过。不使用或清理旧账本。
