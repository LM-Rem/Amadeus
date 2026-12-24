# 2026-12-24 · Qwen3 Embedding 本机中日语义真实验收 #266

状态：已完成

## 任务与基线

- Dot 主控，接 #236真实Gemma3/5 与 #265 语义检索改进。用户 14:07 UTC+8 明确批准仅下载 `qwen3-embedding:0.6b` 并合成语义验收，不读取真实历史、不调用付费 API。官方 Ollama 模型页约639MB，Q8_0，官方模型卡输出1024维，可选CPU测试。实际下载/运行记录独立。

## 改动与决定

- `research/clients/web_embedding_acceptance266.py` 固定回环已安装模型、CPU num_gpu=0/1024ctx、精确GGUF权重/运行驻留、11条合成人工干扰、4个当前问题。报告正确源相似度/排名、负例最近向量不能被当成事实，不运行 Gemma/额外LLM，零外部业务内容。

## 验证与限制

- Ollama pull 成功，639MB、校验SHA后写入此模型manifest。实际CPU `size_vram=0`、固定1024维，三个正例目标均 Top1/Top3。直接score0.8977、margin0.1576；同义0.5831/0.0141；日语0.6663/0.0388；无依据query最邻近其他0.5145/0.0153、目标rank5 score0.2961。首次8条4592ms、热3条215.2ms、四查询563.2ms。3本机向量请求，0真实LLM、0远端API，未读取真实记忆。

## 断点与下一步

- 本次唯一真实向量合成验收已完成并报告用户。模型文件保留，按本机服务空闲释放驻留。实际低相似度和低margin不等于无关，应作为候选加原文核对，不能硬套0.86，也不能把负例最近向量当事实。#265接入实际语义索引，未来真正语义-LLM端到端复验需另行明确许可。

- 官方来源：[Ollama 0.6B 标签](https://ollama.com/library/qwen3-embedding:0.6b)，[Qwen 官方模型卡](https://huggingface.co/Qwen/Qwen3-Embedding-0.6B)。实际CPU计次仅此次机器的实测，不泛化其它配置。
