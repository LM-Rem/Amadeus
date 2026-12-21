# 2026-12-21 · Windows .116 可用性试用

状态：已完成

## 任务与基线

- feat/plan-history，1832260，暂存为空，保留既有并行改动。承接 [.115](2026-12-21-95-windows-privacy-preview.md)、[#32 模型状态](2026-12-21-32-startup-model-status.md)、[#33 播放证据](2026-12-21-33-local-voice-evidence.md) 与 [#34 暂停召回](2026-12-21-34-diary-muted.md)。
- .116 未占用，.115 SHA 一致；只聚合这三个业务切片，不碰肖像、现场听音、设备、模型、其他资料或默认、旧包与现场资格。

## 改动与决定

- 封闭 .115 原 98 项清单，逐文件锁定 8 个经过审查的差异；与肖像、场外、Field 等文件无关。既有试用管理器不变。只有 [真实安装、固定外包和回退门禁](../../../research/clients/windows_usability_preview.py) 通过才落盘唯一外包。

## 验证与限制

- [.116 可用性独立试用](../../../build/windows-usability-preview/Amadeus-Windows-Usability-0.1.0-preview.116.zip) SHA-256 `36a6f6973fdb5645955e67b6c9f21dece1790c9ef280077f0b32e4dc73cac98a`；内包 `3af1e8ae192f7675676afc029994aaaca4ccb37abfcd1bcd7aa2d073ebef9193`；匹配管理器 `9198b3cc33379cb130800b1e68921da712462a7003d137e9ea0b4a1b8a4d4582`，字节与 .115 管理器相同。
- 从实际安装版跑 19 项，模型状态 4、软件排空回执 6、暂停来源/反思 8，再加真实隐藏 Tk 日记流程 1（暂停后不展示、私密往返不自动打开、恢复后手动可查）。真实网络、剪贴板、设备及软件模型加载均由离线夹具拒绝；没有读取用户资料或附真实素材。上述软件排空不代表人听见。
- 实测 .115→.116→.115→.116 四次已安装 Tk 自检，.115 的 DPAPI 旧档恢复合成原文两条；切回仍读同一独立安装的合成模型仓设置，新库及普通替身不变。私密合成不写普通历史。日志 `build/windows-usability-116.log`，同包可由 `python -B -X utf8 -m research.clients.windows_usability_preview --replay` 复验。
- 复用 [#32](2026-12-21-32-startup-model-status.md) 的确切现行源码整仓 698（697 通过、1 平台跳过，0 失败；`build/final-common-startup-32.log`）；amadeus/tests 文件均无更新时间变化，未重复。314 份文档／66 项决策、本地链接和 Git 差异均通过。安装版专项与源码全绿、用户现场声学不是相同证据。

## 断点与下一步

- 独立试用与回退验证已完成，默认和已冻结产物不变。当前无需用户操作；现场用户试听仍必须按其自己的明确许可及独立门禁，不用此预览的软件结论替代。
