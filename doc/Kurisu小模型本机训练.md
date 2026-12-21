# Kurisu 0.6B 本机训练试验

这是一项独立的日语音色实验。原 Live2D 始终默认 F1，现有 1.7B CPU 角色音色入口不变。训练、合成和盲听不走云端，不要求去修改 Windows、Ollama 或其他模型。所有语音、标签、适配器/优化器落在本机 Git 忽略目录，不能随源代码分发。

## 直接使用

- [盲听四个版本](../Amadeus-Kurisu-BlindListen.cmd)：12 段本机 WAV、同三句日语，每组顺序不同。先在每组记 A–D 中最像和最自然的，再展开答案。样本只有三组；本轮没有代替真人打分。
- [和 0.6B 试验版聊天](../Amadeus-Live2D-KurisuPilot.cmd)：关闭旧 Amadeus 窗口后双击，问一个短问题。仍是本机 Gemma 4 12B；日语通过 CPU 合成、不争独显。不支持流式首音；启动器标为试验，失败会明确回退固定声。回退只要关窗，重新开原 F1 或 1.7B 入口。
- 在当前工作区均已生成，不需要重新下载、转码或做训练。SenseVoice 相同两条未用过的日语留出，0.6B 微调和未训量化版均 1/24 字符编辑，三条原创均 0/52；不证明微调后发音更准或更像。192 步旧实验曾出现循环到帧上限，明确未选用。

|相同三条原创日语|波形就绪（秒）|
|---|---|
|F1|0.79–1.04|
|1.7B CPU|5.81–7.80|
|0.6B Base CPU INT8|4.61–5.74|
|0.6B 64 步 CPU INT8|3.47–4.97|

同机小样、不同轮次、不是 P95。最新 0.6B CPU 峰值工作集约 2.44 GiB，冷初始化 3.45 秒；首条在预热后由 Windows 默认输出设备播完，从提交到第一段有效信号约 5.745 秒（PortAudio 输出时钟估计，含整段合成；无麦克风实录）。Gemma 的对话生成时间另计。 Windows 已实际验证已加载的 Gemma 与 0.6B 同开、Esc 取消及后续恢复。一次从合成中断后再提交到下一轮开口为 21.06 秒，包含 Gemma 回答和语音进程重启。若刚开程序时本机 Gemma 的冷加载超时，可等模型就绪后重试；不会自动选择云端。

## 12 GiB 显卡同驻对照

RTX 5070 Ti Laptop 上，稳定 64 步角色音色**能进独显，但当前最快的角色音色组合仍是 Gemma 用 Ollama、语音用现有 INT8 CPU**。同机同三条短日语，现用 CPU 整句波形就绪中位 4.15 秒，恢复同一适配器的原生 CUDA BF16 为 7.36 秒。保持 Gemma 8192 上下文，三条 6–8 字合成回复的热轮提交到整句波形就绪中位为：Ollama＋CPU 1.94 秒，Ollama＋合并微调 CUDA 3.15 秒，独立 llama.cpp 实际 40/49 或 32/49 层放独显＋CUDA 语音分别 3.90 和 4.77 秒。分层换到了显存余量，没有换到更快的整条对话。这不是流式声学首音、长对话或主观音色结论；F1 默认保持不变。

[本次硬件数据、条件和离线复测入口](archive/handoff/2026-12-21-50-tts-gpu.md)。

## 本机复现准备

在仓库根执行。已有的 Qwen/OpenVINO 运行包见 [1.7B 本机试听与复建](Kurisu语音CPU试用.md)。先保留原安装，只额外装 pilot 依赖，CUDA 轮包约 1.8 GiB 下载。不会写入全局 Python。本机模型和数据分别由用户放在 `models/Qwen3-TTS-0.6B` 和 `assets/Makise_Kurisu_Voice`，必须含模型和编解码器 safetensors、音频和分割元数据，不自动拉取。代码拒绝读取目录外音频或远程模型定义。

```powershell
$env:UV_CACHE_DIR = Join-Path (Get-Location) 'build/kurisu-wheel-cache'
uv pip install --python .\.venv\Scripts\python.exe --target build/kurisu-pilot-cuda --only-binary ':all:' --no-deps --default-index 'https://download.pytorch.org/whl/cu130' 'torch==2.11.0+cu130'
uv pip install --python .\.venv\Scripts\python.exe --target build/kurisu-pilot-deps --only-binary ':all:' --no-deps --default-index 'https://pypi.org/simple' -r requirements-kurisu-pilot.txt
.\.venv\Scripts\python.exe -B -X utf8 -m research.voice.kurisu_pilot_data
```

依赖：PyTorch 2.11 和官方 CUDA 13.0 轮包（BSD-3-Clause，用于 Windows 上的 BF16/SDPA）；PEFT 0.18.1（Apache-2.0，低层 API 只在原模型注意力注入 LoRA）；其余为本机参考向量所需的 librosa 滤波依赖和独立 NumPy 版本。官方 CUDA 若不可用，可先用 `audition --device cpu` 跑不训练基线；脚本不会自动尝试不受支持的 CPU 微调或切换网上推理。显存不足时训练退出；先关掉自己正在使用的大模型，并等其它任务自然结束，不必停掉 Ollama 服务。续训不覆盖既有 checkpoint，也不通过不安全的 pickle 导入优化器。

## 本机训练、导出和生成盲听

以下用于**尚无这些同名产物**的工作区。在已有试验结果上复跑请另用标签，不会覆盖同名训练或音频目录。CPU 转换过程需至少 9 GiB 可用系统内存；训练另需至少 8 GiB 可用独显，始终以脚本检查结果为准。不要在别人使用本机模型时卸载他们的会话。

```powershell
.\.venv\Scripts\python.exe -B -X utf8 -m research.voice.kurisu_pilot train --steps 64 --save-every 32 --tag pilot-stable
.\.venv\Scripts\python.exe -B -X utf8 -m research.voice.kurisu_pilot_export --checkpoint pilot-stable/step-0064 --tag ov-stable
.\.venv\Scripts\python.exe -B -X utf8 -m research.voice.kurisu_pilot_export --base-reference --tag ov-base
.\.venv\Scripts\python.exe -B -X utf8 -m research.voice.kurisu_pilot_cpu --bundle ov-stable --tag stable-cpu-ov --heldout 2 --holdout-offset 2
.\.venv\Scripts\python.exe -B -X utf8 -m research.voice.kurisu_pilot_cpu --bundle ov-base --tag base-cpu-ov --heldout 2 --holdout-offset 2
.\.venv\Scripts\python.exe -B -X utf8 -m research.voice.kurisu_pilot_compare compare
.\.venv\Scripts\python.exe -B -X utf8 -m research.voice.kurisu_pilot_compare page --baseline base-cpu-ov --pilot stable-cpu-ov
```

从已有停止点恢复，追加类似参数： `train --resume pilot-stable/step-0032 --steps 64 --save-every 32 --tag pilot-resume-check`。旧配方与新版校验标记不同，不能混用。训练和 CPU 推理隔离，输出设备主动试听用 `--play-first`，默认不播放。

## 比较与成功条件

比较相同的短句：带固定参考向量的未训练 0.6B、同样参考的微调版、既有 1.7B CPU 和 F1。参考、训练和留出以场景、规范化台词与音频哈希严格隔离。模型改进以留出发音和同句盲听为准，不以训练损失下降、一个 ASR 分数或节奏主观猜测定胜负。新样本用原创台词；留出原始台词、参考 WAV、训练 manifest 和生成音频均不入 Git。粉丝模型/数据不是任何官方授权，也不能用来冒充表演者本人。

[验证记录、当前实测及后续](archive/handoff/2026-12-19-11-kurisu-pilot.md)。

