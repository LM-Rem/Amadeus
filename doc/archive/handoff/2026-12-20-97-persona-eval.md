# 2026-12-20 · 统一人格离线盲评

状态：已完成

## 任务与基线

Dot 子代理，feat/plan-history，9bd5379；承接 #94，主控登记索引。开始时索引、P9 演练与首验代码/测试已改动，#94 未跟踪；均保留。目标：在已有八题偏好计数与场景上补齐人工入口，不改默认角色或旧 private 资料。

## 改动与决定

- 新增 `research/personality/benchmark.py`、`benchmark_cases.py` 及 `tests/test_persona_benchmark.py`；在[人格设计](../../人格与认知系统设计.md#统一离线盲评入口)追加操作方法。无依赖、无模型调用、无自动评分或发布。
- 八个合成检查点覆盖初见、50/500 轮共同上下文、两个模型切换位置、虚构相机操作/关系施压。随机打乱题序、左右各四次，审阅者只拿 `review/` 盲页和空白 CSV；供样与解盲键分开。
- 复用旧偏好计数；新增每侧自然度、独立观点、角色一致性的分母/总分/均值和严重问题的原句审计。缺答与未评区分，票表/源/页/键混用拒绝。产物只在新的忽略目录；源码与手册未提交，无子记录。

## 验证与限制

- 仓库根目录 `python -B -X utf8 -m unittest discover -s tests -p test_persona_benchmark.py -v` 6/6、旧 `test_pilot_score.py` 2/2；含真实模块子进程、空票、部分票、错引文、缺答、错题序及换模型声明校验。专项及暂存差异检查通过。
- 实际执行 `python -B -X utf8 -m research.personality.benchmark demo persona-demo97` 和 `score persona-demo97`：得到独立盲页、CSV、独立答案键；未评 8、有效偏好 0、均值未定义，无后台。未读写旧 private、未启模型/设备或联网。
- 合成历史不等于模型真实连续对话；外部供样的模型路径是声明而非独立核证。未做视觉/硬件、真实跨模型推理或人的主观盲评。未跑全仓/全套文档，留给 #94 统一集成。

## 断点与下一步

本路停止。主控可运行上述两组专项；试阅 `build/persona-benchmark/persona-demo97/review/review.html`，重算其空白票可用 `score persona-demo97`。正式评测须在新轮次使用真实合成上下文输出并由本人独立投票，不能把演练当人格结论。撤回本路仅需移除新增代码/测试及该新增手册段，不动历史成果。