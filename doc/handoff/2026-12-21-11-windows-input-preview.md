# 2026-12-21 · Windows .118 本机输入试用

状态：已完成

## 任务与基线

- Dot 原生子代理，feat/plan-history@1832260，保留已有未提交工作。基于冻结 [.117](../archive/handoff/2026-12-21-22-windows-setup-preview.md)，合入 [#12 识别素材](../archive/handoff/2026-12-21-12-preview-asr-opt-in.md)、[#16 USB 配对](../archive/handoff/2026-12-21-16-usb-link-repair.md)、[#19 检索整理](../archive/handoff/2026-12-21-19-rank-event-parts.md)。[#14](../archive/handoff/2026-12-21-14-video-fixture-tk-cleanup.md) 是测试夹具，不打包。PortraitLab 和冻结日常入口未改。

## 改动与决定

- 独立产物 [Amadeus-Windows-Input-0.1.0-preview.118.zip](../../build/windows-input-preview/Amadeus-Windows-Input-0.1.0-preview.118.zip)，外包 SHA-256 `3cc3582341f3f2dc3c75794ec4d542472126c02c596f235c7d2dc3e7b464f0ec`。外层只有说明、清单、内包和匹配的管理器；内包 SHA-256 `417d3da9cdd5cdb8ae3d5ce0ac15a259d23fa0d553746e9e168c75686db5e1a7`，管理器 `09e784a119e483c661b36634fd8766fdbf140bca279bb82ee61aa037ebeefc1a`。继承旧包 98 个固定白名单，恰 12 个已审成员变更；管理器只有相同的已审核模块变化，未打包任何模型、权重／词表、音频、角色素材、依赖、设备凭据、配置或个人档案。
- 文字可直接试用；`launch gemma` / `launch live2d` 仅在明确指定试用根和本机 `--asr-root` 时核验识别素材。不存在、内容不符或不可用时走文字，不记住 ASR 目录，也不主动开麦。选择已有 Ollama 模型仓与准备角色及识别素材是独立步骤。旧 .117 没有 ASR 参数，外包核对仍为 `5bb42a1962342da7df60ba89b3dabf217851871a556ff8fb64f0b0519ead6347`。

## 验证与限制

- `python -B -X utf8 -m research.clients.windows_input_preview` 退出 0。实际管理器从空根装入两完整发布包，11 项实装检查全部通过（可信 USB 合成重新配对 7、排名等价 3、无素材隐藏 Tk 文字和私密往返 1）。另以真实管理器和实装运行模块分别核对 Gemma/Live2D 显式参数和两份合成字节的暂存，错误目录／错误摘要均继续文字，无选择不暂存，退出清理且不改素材原件；不支持模式与 .117 显式参数被拒。角色渲染、CPU 推理和设备是此次实装夹具的非目标。
- 真安装实测 .117 → .118 → .117 → .118、四次 Tk 合成自检、.117 原管理器复验、两版本 DPAPI 档案独立、旧两轮档案恢复、合成普通档案摘要不变、私密不侵入、试用模型仓设置仍在。全为隔离合成素材，未打开用户录音、麦克风或外部服务。
- 源码独立证据见 #12：整仓 735 项（734 通过、1 跳过），定向 42/42，按已封存清单复制的源码仅做过一次 CPU 合成话音成功。因为本轮未再改产品源码，没有重复整仓、真实模型或硬件测试；不能把源码 CPU 数据当作 .118 真人声学、全双工或 P95。

- 335 份文档与 66 项决策校验通过，Git 暂存／工作区差异检查通过。

## 断点与下一步

- 只封存一个独立非默认 ZIP，没有更新冻结 .117、现场默认或触发任何部署／安装到日常环境。下次可用 `python -B -X utf8 -m research.clients.windows_input_preview --replay` 重放已固定外包的隔离安装；真人有空时才需要另行验收听感、麦克风和端到端时延。本轮无需用户操作。
