# 2026-12-23 · 日用 Web 完整表情动作与口型分离

状态：已完成

## 任务与基线

- Dot 原生 GPT-6.2 Astra Ultra；`feat/plan-history` / `9e25e5d`；接 [#115](2026-12-23-115-parallel-core-coordination.md)。保留其他代理已有变更。对照 Windows 的 `clients/live2d/source-viewer.js`、#114 日用舞台与用户已选 `assets/live2d/kurisu-new` 模型清单。
- 原日用 Web 只解析 smile1、shy、surprise 三个表情片段，另用空中性状态，无播放 motion3 曲线通道。实际清单为十种表情、十五组动作。所有参考资产从现有本地私用校验包读，不修改或分发模型。

## 改动与决定

- `clients/live_ui/stage.js`：从已校验包中按既有 manifest 编译全部 exp3 和 motion3。继续沿用 33 个摘要、原 CSP 与不透明 iframe；没有新外部依赖或按标签下载资源。规范名 anger、joy、neutral、sadness、shy、shy2、smile1、smile2、surprise、unhappy，动作另含 random1–random5，旧 smile 兼容映射 smile1。模型静态 joy/smile1/smile2 相同、sadness/unhappy 相同，不把不同标签冒称不同素材。
- 舞台控制 `face:标签` 持续到替换/清除，不因 TTS 分段或闭口而闪回；新旧标签 180ms 过渡。`motion:{name,revision}` 仅接递增非负安全整数，按一次动作时钟混合四种曲线，入/出约 180/260ms，过期不积压、不循环；`none` 可停。表情优先于重叠轨，PCM 是 ParamMouthOpenY 唯一来源，零采样及时闭口。Esc/clear/pause、窗口隐藏回中性并取消动作；旧动作版本不会因重试复播。
- 独立 `tests/test_live_stage121.cjs` 与 `research/clients/live_stage121_checks.mjs`。主代理维护父页接线，使用原生动作/表情标签，并在原有真实 Edge 测试中提供 `--stage121`。回滚按三个独立文件和父页接线进行；未动资产与数据库，未提交、推送、部署或调用付费 API。

## 验证与限制

- `node --test tests/test_live_stage121.cjs`：4/4。覆盖 10/15 及映射、滤除录制嘴部、表情过渡和持有、动作+PCM同帧、打断、重复 revision 不重启、线性/贝塞尔/阶梯/反阶梯曲线。
- `node research/clients/web_live_ui_smoke.mjs --stage121` 于 Windows 隔离无头 Edge、真实本地角色包及 Cubism Core 实测：输出 `stage121:true, realLocalCore:true, expressions:10, motions:15, movingTracksObserved:15`；从父页经 postMessage 逐项控制，并在写入真实 Core 后读取参数，验证录制动作不抢占 PCM、试读值约 0.74 后回零、无音频间隙表情仍保持、同修订重发及明确 clear 回中性。不是生成真实语音、主观听感或手机验收。
- 同一大套件完成 #121 舞台专项后，在共享日程上下文的首轮对话断言 `turn 1 completed with agenda context` 超时；该次整套不能记通过。已报告主代理独立修复/复测，避免并发重复启动 Edge。

## 断点与下一步

- 该舞台专项与真 Core 参数证据已收口。`stage.js` 不负责选择模型输出或何时收回表情；父页/模型接线、日用整仓回归、何时部署由主代理统筹。真实模型是否按场景选得自然、ECS/真实手机新版本均未验。
