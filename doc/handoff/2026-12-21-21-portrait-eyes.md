# 2026-12-21 · 三图对齐与眼部合成

状态：待用户

## 任务与基线

- Codex，feat/plan-history，1832260，无暂存，55 修改、10 删除、211 未跟踪，全数保留。承接[胸像](2026-12-21-20-portrait-bust.md)，持续推进到需要用户操作。

## 改动与决定

- 仅在 PortraitLab 做独立实验，原图只读。
- stage.html、stage.js、motion.js、model.js 实现独立原创矢量测试角色及静音播放器。Edge 预览可用。拟用已装 Edge 无头渲染与 FFmpeg 8.0 full（本机 GPL 构建，单独进程，不分发）导出，Node 24.11.1（MIT，内置断言）检查曲线。均为可选本地工具，替代路径为普通浏览器直接打开舞台。

## 验证与限制

- Edge 实测三图按 175 px 瞳距归一，近景转 -10.1°，下颌偏 (+18,-5)，三视图约 (-1,+1)。仅目测点，保留正视图轮廓。
- Edge 无头导出异常，改用本机 Chrome 独立配置在沙箱外导出原创角色。两套四秒镜头各 97 帧通过，三十秒片段各 721 帧解码成功，717 帧边界报警。按模型肩部几何单列下边缘准备复查。保留首轮失败记录。Node 曲线测试通过。

## 断点与下一步

- [同脸静态校样](../../PortraitLab/eyes.html)及 eyes.js、eye-layer.js 已补侧发，放大下仍有接缝。Edge 910 × 1140 最终五态截图 output/check-*.png 对比，直视与回正胸像及眼部像素完全相同，其他三态胸像变化仅在眼部。原眉以底图为主，尚未完整拆出独立眉层。
- [舞台](../../PortraitLab/stage.html)及 render.html、render.js、render.py 的成品在 PortraitLab/output/，每个目录含 MP4 与 report.json。采用 vector-listen-17-eoarmwzp、vector-doubt-17-313o28yz、vector-scene-17-go__x0dn 和 vector-listen-29、vector-doubt-29-5fb9c_te、vector-scene-29-ou2df06b。三十秒两次复跑逐帧对照，原报警全是 y≥480 的肩缘，每帧最多 18 像素，两版均无其他越界，复跑文件分别与初次 MP4 摘要一致。抽查倾听与交互关键帧。未测峰值显存、真实音频、角色绑定或本地视频模型。
- python -m unittest discover -s PortraitLab -v 两项通过。node PortraitLab/test_motion.js 和 node PortraitLab/test_stage.js 通过，覆盖合成时钟下三处打断、重复打断及标记。python -m unittest discover -s tests -v 沙箱外 750 项中 749 通过，Linux FIFO 一项跳过，见 build/portrait-eyes-tests.log。python tools/check_docs.py 通过。
- 无后台任务，无上传、付费、提交或业务端改动。新增文件未跟踪，README 已同步。回退可撤下本轮校样、舞台、导出和 JS 测试及其说明，保留所有原图和前次工作稿。
- 下一步请用户无提示看三十秒片，反馈能否区分倾听、思考、准备回答及突兀时间点。依据反馈修曲线，之后再做转头补画与角色绑定。当前仅通过原创角色的技术检查，不能代替自然度或红莉栖动画验收。
