# 2026-12-22 · 北京百炼单次供应商首验

状态：已完成

## 任务与基线

- Dot 子代理，feat/plan-history@ba7fe80。承接 [文字适配](2026-12-22-58-dashscope-text-profile.md)、[语音适配](2026-12-22-52-dashscope-tts-preflight.md)及 [ECS60 真机合成演练](2026-12-22-63-ecs60-live-rehearsal.md)。工作区含多路未提交变更，未暂存，均保留。
- 只准备可在冻结代码槽旁独立运行的首验工具；不访问账号、不使用真实密钥、不发送模型请求、不改常驻单元或冻结包。

## 改动与决定

- 阶段一确认 ECS60 冻结应用 ZIP 的路径、大小及独立 SHA，无需从供应商下载软件或变更冻结源码。只新增 [独立脚本](../../tools/dashscope_first_probe.py)、tests/test_dashscope_first_probe.py 和[用户操作手册](../北京百炼单次首验.md)。主代理登记共享索引，保留其他任务写集，无提交、发布或部署。
- 阶段二：无参数 0 请求；显式离线 `--check-runtime` 以 Python -I -S -B 从固定哈希 ZIP 导入，拒绝被替换的包。经用户另行明确费用同意后，才由用户亲自在 Linux 私有 TTY 运行 --run-once。Key 仅 getpass、无回显，禁止退回显和 core dump，不读环境/文件。无控制台访问，不保存真实值。
- 阶段三：使用同一北京工作空间固定 HTTPS 主机且没有备选；实际冻结适配器：一次 qwen-flash 带 80 输出 token 上限及项目双语合同；成功才一次 qwen3-tts-flash，固定日语测试句、预置 Maia 音色。绝不转发模型输出或历史，不回放/写 WAV/跟随音频 URL，摘要只含状态、耗时、PCM 帧数。专用目录 0700，持久 AMB1 账本排他创建；两次共用日/月额度，每类进程额度1，失败不退，旧文件即便跨天也阻止再运行，并非金额硬上限。回退：不运行独立脚本，原服务不受影响。

## 验证与限制

- Windows `python -I -B -S tools/dashscope_first_probe.py`：`{"status":"dry_run","requestsSent":0}`。以独立已知内包实测 WSL 隔离 ZIP 导入，得到两个冻结后端及持久预算模块。
- `python -B -X utf8 -m unittest -v tests.test_dashscope_first_probe`：Windows 共 8 项（6 通过，2 个 Linux 终端/冻结实际入口特定测试跳过）；Ubuntu WSL 同命令 8/8 通过（1.25s）。冻结 ZIP 启动真实入口/适配器，模拟合格双语和 TTS、2 个 PCM 帧、未打开网络；其余覆盖 80 帧、独立固定请求、文本失败不调语音、语音失败不重试、隐藏供应商错误、旧/空账本、无 TTY、参数误粘 Key 不回显、拒绝非本工作空间语法、错误发布包。首次测试内 2 条断言使用错误的“剩余次数字段名”，改读实际 remaining 后通过；未改产品协议。
- `python -B -X utf8 tools/check_docs.py` 434 份文档、66 决策、链接及 JSON OK；git diff --check 与 --cached --check 通过（既有行尾提示）。未跑整仓：只新增独立工具，整仓由主代理统筹。
- 实际服务商、账单、权限、个人 Key、真实内容/语音质量均未触及。脚本只限制同一静态主机且未删除/回滚的计数；不承诺人民币硬限额、提供商日志策略或绝对内存可擦除。官方别名/非预期 JSON 或 SSE 可能使实际响应失败，边界不自动放宽。

## 断点与下一步

- `tools/dashscope_first_probe.py` 文件 SHA-256 `fb9eda9131cf2743186ac3581c1f75d4cad4ed263f8f80c187c088046a188ac9`；冻结 ZIP 未修改。没有运行中进程，没有真实 ECS 文件上传、请求或费用。本任务结束；主代理按用户**最新授权**决定是否移交给操作员。若授权未得到或费用硬上限无法确认，停在离线，不让用户提供 Key 到聊天。
