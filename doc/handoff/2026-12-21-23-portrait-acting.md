# 2026-12-21 · 截图参照与表演修订

状态：待用户

## 任务与基线

- Codex，feat/plan-history 1832260，无暂存，57 修改、10 删除、232 未跟踪，原状保留。承接[眉层](2026-12-21-22-portrait-brows.md)。用户反馈眼位偏低、细节稀少、神态生硬，旧版未通过观感验收。

## 改动与决定

- 参考用户提供的 23 张截图，保留原件，不外传。
- [舞台](../../PortraitLab/stage.html)、stage.js、model.js、motion.js、render.js、render.py、test_motion.js、[说明](../../PortraitLab/README.md)更新为白大褂校样 02，导出 JSON 版本 2。保留业务协议和 P5 入口。未新增依赖、提交或推送，子项目仍未跟踪。可用 output/acting-v1 同名脚本恢复旧舞台，测试和说明需同步回退。

## 验证与限制

- 浏览 01–23，02 估计头顶 y=23、瞳心 y=323、下颌 y=520，眼位约 60%，前版约 65%。18 看虹膜与睫毛，19–23 看眼睑与微笑。静帧不能确定动作速度。
- Edge 查看舞台与关键帧。python PortraitLab/render.py 分别导出 listen、doubt、scene（17），本机 Chrome 软件绘制各用 4.81、4.34、103.01 秒，FFprobe 核对 512 × 512、24 fps、97/97/721 帧。区域外变化帧均为 0，抽看倾听闭眼和交互十二帧。报告在 PortraitLab/output/acting-v2-各镜头名-17/report.json，视频同目录。未测峰值显存，未导出 29，未接音频或业务绑定。早期拼图 acting-refs.png 只含首图，以 ref-grid.png 为准。
- node PortraitLab/test_motion.js 和 node PortraitLab/test_stage.js 通过，两套曲线覆盖口型停顿、眨眼、笑、姿态变化幅度及打断。python -m unittest discover -s PortraitLab -v 两项通过。python -m unittest discover -s tests -v 在沙箱外 766 通过，1 项 Linux FIFO 跳过，日志 build/portrait-acting-tests.log。python tools/check_docs.py 通过。

## 断点与下一步

- 无后台任务。先看 output/acting-v2-scene-17/scene.mp4，下一步据用户觉得最突兀的时刻调整。小角度转头仍是二维近似，静帧不能证实连续观感。未宣称通过用户验收。
