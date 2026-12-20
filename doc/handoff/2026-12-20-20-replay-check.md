# 2026-12-20 · 同日草稿删除证据门槛

状态：已完成

## 任务与基线

Dot 子代理；feat/plan-history，起始 9bd5379。接 #13；工具、测试和独立生产者已有未提交修改，均保留。索引与整仓回归由主控负责。

## 改动与决定

只改 tools/first_story_gate.py 与 tests/test_first_story_gate.py。显式冲突模式在原有冲突与通用门槛外，还要求生产者确认同日草稿已删除、冷启动仍为空且电脑无额外修订的精确完整行，报告增加 same_date_delete_proof。滚动输出仅长期保留两个有限标记，不扩充日志；默认不要求新增标记或报告字段。

## 验证与限制

python -B -X utf8 -m unittest tests.test_first_story_gate -v：13/13。覆盖两项里程碑各自缺失、近似文本、缺少原有重放证据及两行均被 50 行进度挤出。git diff --check 指定工具和测试通过。未启动模拟器，未修改实测工件；单测不替代真实回放。

## 断点与下一步

本路停止，无后台。由主控独占运行 Amadeus-First-Story-Check.cmd --isolated-emulator --require-daily --conflict，检查实际输出的两个字段及原有门槛。
