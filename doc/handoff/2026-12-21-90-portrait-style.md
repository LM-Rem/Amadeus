# 2026-12-21 · 红莉栖清透配色试稿

状态：待用户

## 任务与基线

- Codex，feat/plan-history，1832260，接[首稿](2026-12-21-85-portrait-art.md)。无暂存，41 修改、10 删除、130 未跟踪，保留并行工作。

## 改动与决定

- 两版风格均未定稿。以用户新图 01 为主要画风参考，02 为辅，保留原角色识别特征。
- 内置 imagegen，具体版本不可核验。新增 PortraitLab/assets/kurisu/portrait-v03.png 和 portrait-v04.png，提示词在 PortraitLab/private/kurisu/清透立绘提示词.md。均为本地忽略文件，未改原图、旧稿和首帧。

## 验证与限制

- 已目检两图并核验尺寸 1024 × 1536。python -m unittest discover -s tests -v 671 项中跳过 1 项，其余通过。子项目两项及 python tools/check_docs.py 通过。白底未拆层，未测动画。

## 断点与下一步

- V03 微扬下巴，V04 正面平视。待用户评估色彩及神态，再确定基准图。无后台任务，未提交。
