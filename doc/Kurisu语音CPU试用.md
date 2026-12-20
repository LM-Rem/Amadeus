# Kurisu 音色 CPU 试用

**要试听：** 关掉已打开的 Amadeus，双击 [Amadeus-Live2D-Kurisu.cmd](../Amadeus-Live2D-Kurisu.cmd)。文字仍用本机 Gemma 4 12B，角色窗不变。只将日语朗读切换到本机权重里的 `kurisu`；可从命令行改用 `--qwen-voice amadeus` 或 `--qwen-voice phone`。原来的 [Amadeus-Live2D.cmd](../Amadeus-Live2D.cmd) 仍是更快的 F1，回退只需换回原入口。扩展不可用、系统空闲内存不足或超时时，当前程序会提示并回退固定声，不自动换到云端。

选择 CPU 是为了给 Gemma 保留显存。实际在这台 RTX 5070 Ti Laptop 12 GB 设备上，用空请求加载 Gemma 后整卡占用从 1735 MiB 到 10219 MiB，剩 1726 MiB。预留其它桌面进程与加载波动后不适合再常驻完整独显语音模型。FlashAttention、反复卸载 Gemma 和改系统配置均未使用。

|路径|结果|
|---|---|
|原模型 PyTorch CPU BF16|成功加载；限时未出首句，不作为产品选项。|
|原模型 PyTorch CPU 动态 INT8|三句约 22.22、18.00、15.78 秒；波形均约 4.4 秒，触及代码帧上限附近。峰值工作集 11297 MiB，不用于对话入口。|
|OpenVINO CPU，talker INT4、code predictor INT8|三句约 5.39、5.70、3.85 秒（含一条与实际 Gemma 请求重叠），PCM 为 24 kHz。启动约 4.47 秒，测试峰值工作集约 3394 MiB，Gemma 仍在独显。两条可由本地 ASR 辨认；另一条错一字，不等于音色或发音已人工验收。|

耗时是出完整短句波形的时间，不含 Gemma 生成、声卡延迟，也不等于流式首音。CPU 试听比 F1 慢；典型短句预计仍等几秒，实际取决于内存、负载和内容。每段有长度上限，长答案按句读分段；Esc 取消语音合成时只关闭本入口自己的 CPU 子进程，不停止 Gemma，下一句可重新启动。关闭客户端不保留该进程。音频仍由原窗口声卡通道播放和驱动口型；没有增加录音或云服务。

## 更新时如何本机复建

当前机器的试用包已经建好，不必重复此步骤。用户权重来自 [starrydark 的同人仓库](https://huggingface.co/starrydark/Makise_Kurisu_Qwen3_TTS)，需要本机已有 `assets/Makise_Kurisu_Qwen3_TTS`；这个发布不把角色或表演者音色授权给使用方。不要分发该权重、派生二进制或伪装成官方录音。不下载、不读取已有参考录音；不会把文本或波形送云端。

依赖为 [Qwen 官方运行时](https://github.com/QwenLM/Qwen3-TTS)、[OpenVINO GenAI](https://openvinotoolkit.github.io/openvino.genai/docs/use-cases/speech-generation/)（Apache-2.0）、Optimum Intel/NNCF（Apache-2.0）及 CPU Torch 等。以下只安装官方轮包到 Git 忽略目录，复用普通 F1 环境的 NumPy/声卡包。主环境 Torch 2.16 不提供导出器所用的 TorchScript tracing，因此只在转换时额外使用独立的 Torch 2.11。导出与量化的系统 RAM 要求大于运行，建议至少 13 GiB 空闲，不在用户忙时自动执行。

```powershell
$env:UV_CACHE_DIR = Join-Path (Get-Location) 'build/kurisu-wheel-cache'
uv pip install --target build/kurisu-runtime --only-binary ':all:' --no-deps --default-index 'https://pypi.org/simple' -r requirements-kurisu-tts.txt
uv pip install --target build/kurisu-export-torch --only-binary ':all:' --no-deps --default-index 'https://download.pytorch.org/whl/cpu' 'torch==2.11.0+cpu'
.\.venv\Scripts\python.exe -B -X utf8 tools/prepare_kurisu_cpu.py
```

[复建工具](../tools/prepare_kurisu_cpu.py)仅接受本机 12Hz CustomVoice safetensors，禁用远程代码、联网查找和其它权重格式。它在已固定官方轮包上只处理未使用的 25 Hz 和参考音频导入，用 Intel 已发布的 CPU 导出和 NNCF 转换。输出的 `.bin` 是本机产生的 OpenVINO 纯张量布局，有同名 `.xml` 及完整性清单，不是 Python pickle。运行选择前检查生成包及组件路径、摘要和类型，不读取模型目录的 README 或运行附带脚本。

源码、运行包和实际权重独立。再次复建不会覆盖现有 `build/kurisu-ov-cpu`，可在手动移走旧产物后重建。旧入口或 F1 不依赖这些新文件。见[交接与复测](archive/handoff/2026-12-19-10-kurisu-tts.md)。
