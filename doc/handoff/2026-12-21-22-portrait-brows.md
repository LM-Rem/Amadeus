# 2026-12-21 · 静态独立眉层

状态：待用户

## 任务与基线

- Codex，feat/plan-history，1832260，无暂存，55 修改、10 删除、228 未跟踪，保留原状。承接[三图](2026-12-21-21-portrait-eyes.md)，继续独立可做的眉层校样。

## 改动与决定

- 原眉位于眼窝裁剪区之外，分离眉形与眼部绘制。
- 更新 [静态校样](../../PortraitLab/eyes.html)、eyes.js、eye-layer.js 与 README。局部沿发丝方向补底，两侧眉峰可分别抬起 11 px，疑惑组合左眉和 82% 眼睑开度。撤回本轮可恢复前一版四文件，原图与舞台未动。文件仍未跟踪，未暂存或提交。

## 验证与限制

- Edge 1200 × 790 实测 output/brow-*.png 八态。以直视为基准，左眉变化仅在胸像相对 (152,183) 到 (212,197)，右眉 (253,184) 到 (312,196)，眼睑变化从 y=200 开始。回正与直视胸像及局部无像素差异，原画对照区全程不变。放大后发丝与眉线交界仍有插值痕迹。
- python -m unittest discover -s tests -v 沙箱外 749 通过、1 项需 Linux FIFO 跳过，见 build/portrait-brows-tests.log。子项目 2 项、node PortraitLab/test_motion.js、node PortraitLab/test_stage.js、python tools/check_docs.py 通过。ffprobe 复核三十秒节奏 17 为 512 × 512、24 fps、721 帧。

## 断点与下一步

- 待用户观看 PortraitLab/output/vector-scene-17-go__x0dn/scene.mp4，评价静音下各意图的辨识度与突兀帧。下一步据此决定动作调整。原创测试角色未代替正式绑定，未测真实音频或真人主观结果。无后台任务。
