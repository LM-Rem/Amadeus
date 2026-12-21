# 2026-12-21 · 低预算角色表现子项目

状态：待接手

## 任务与基线

- Codex，feat/plan-history，1832260，承接 [倾听反馈](../archive/handoff/2026-12-21-49-live2d-feedback.md)。无暂存，已有 40 修改、10 删除、103 未跟踪，保留并行工作。
- 建独立子项目，图像指定 GPT Image 2.6，视频本地优先、免费其次、付费最后。

## 改动与决定

- 在根目录隔离 PortraitLab，不接入业务运行时。
- [子项目入口](../../PortraitLab/README.md)记录首帧、两个镜头和本地优先路线。新增 trial.py、test_trial.py、.gitignore，均未跟踪，未提交。撤回仅需移出子项目并撤本条登记，保留私人数据。无子代理、无上传、未采集设备、未安装或付费。

## 验证与限制

- 已核对基线及 P5 现状。
- python -m unittest discover -s PortraitLab -v 两项通过。默认预检如实报缺图和源码。忽略规则和子项目本地链接核对通过。
- python -m unittest discover -s tests -v 沙箱首轮 12 项访问拒绝、2 项目录联接失败，沙箱外复跑 668 项通过含 1 项 Linux FIFO 跳过。python tools/check_docs.py 通过。日志在 build/portrait-lab-79-*.log。
- 本轮建项完成。未验证绘图入口的实际版本与额度，未下载或运行视频模型，12 GB 为历史记录，未测画质、耗时、显存或角色绑定。

## 断点与下一步

- 下一阶段由 Codex 确认可选的 GPT Image 2.6 入口和免费额度，先做单张基准图，再按 README 准备 listen-17。无后台任务。生成配置不等于完成推理。
