# 2026-12-21 · 红莉栖基准立绘

状态：待用户

## 任务与基线

- Codex，feat/plan-history，1832260，接[表现方案](2026-12-21-84-portrait-doc.md)。无暂存，41 修改、10 删除、118 未跟踪，保留并行工作及用户四张参考图。

## 改动与决定

- 用户指定质感参考优先，开始首张资产制作。
- 查看四张用户图，内置 imagegen 生成 PortraitLab/assets/kurisu/portrait-v01.png 与 portrait-v02.png。提示词在 PortraitLab/private/kurisu/首轮立绘提示词.md，均本机忽略，未改原图或首帧。具体版本不可核验。

## 验证与限制

- 已目检双稿、解码尺寸均为 1024 × 1536，核验 Git 忽略。子项目两项测试通过，python -m unittest discover -s tests -v 共 668 项，跳过 1 项，其余通过。补登记并行 #86 后 python tools/check_docs.py 通过。未拆层、绑定或测动画。

## 断点与下一步

- 两张带背景候选已保存，无运行任务。待用户选定神态与质感，建议以 01 正脸结合 02 的细节，扩大头顶及侧边留白后再扩展多角度。未提交。
