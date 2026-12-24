# 2026-12-24 · 分量日用角色授权与表现 #254

状态：已完成

## 任务与基线

feat/plan-history cb2dc4a；承接 #241/#240/#246，#248 当前负责 Daily 文件，先独立新 adapter 和测试。复用原日用 Live2D stage（隔离沙盒、固定运行时和模型摘要），不加载真实角色素材或任何生产目录，全部合成空壳测试。保留既有未提交改动。

## 改动与决定

- `ComponentAvatar` 独立 adapter 固定受信宿主配置的 canonical 本机 .av86 路径及确切整包 SHA；真实格式按原模型30 + runtime3 pins 验证所有分量，浏览器仍使用原 opaque sandbox 及固定脚本 CSP。路径/身份/整包或成员不匹配拒绝，无角色上传、资源文件目录路由、任意URL、自动替换角色。空壳测试模式只认固定合成 bytes，禁止作为真实角色，synthetic persistent host 也拒非 fixture。
- #251 双端冻结之后才定点更新 `web_component_daily.py` / `web_component_persistent_host.py`，可信构造器 `avatar_backend=None` 默认关闭。真实角色 GET 限同一回环 TLS、当前普通会话的显式授权；包 GET 要短 lease（无路径选择），stage GET 要当前 owner 有效 grant。重新校验每次读取，前端持有 RAM，不读取先前 IndexedDB 包内容，不写持久包缓存；登录清除旧缓存、手动点击后再授权、浏览器也验整包摘要；卸载、隐藏/离线、私密/注销、轮询撤权清除当前舞台、声画状态和旧缓存。轮询1400ms、超时1400ms，不能承诺撤回已经浏览器收到的字节。不会自行开启公网角色服务。
- #240 普通实际提交同 op/答复摘要的 face/motion 仍由原日用模型回执传递，表现轮询独立检查当前答复来源（撤回时口型/表情/动作归零），音频分段仍来源绑定且 Esc 可停；#246 临时图文不使用无来源的持久表现。
- 测试仅合成固定空壳（与真实 Cubism 渲染明确区分）、静音 WAV 与测试分析器数值，无真实声音合成、版权素材/用户角色包读取、分发或模型付费调用。

## 验证与限制

- Windows/WSL 各46/46：`python -B -X utf8 -m unittest tests.test_web_component_avatar254 tests.test_web_component_perception246 tests.test_web_component_daily_compute241 tests.test_web_component_daily232 tests.test_web_component_speech240 tests.test_web_component_persistent245 -q`（Win27.361s / WSL15.984s）。#254 含9项：固定包格式/分量校验、权限过期/撤销、同长度改动、HTTPS 身份/Origin/租约/会话隔离与分离舞台 CSP、撤答复不再给旧表情权限、真实日用 JS 不先启动旧缓存、持久合成宿主只能使用固定空壳且停止即清除 grant。首轮 Windows 文件句柄时间戳不稳定误拒，修复为同 inode/dev/size及精确整包/分量摘要后双端通过，未降低内容授权。
- `node research/clients/web_daily_avatar254_browser.mjs`：原日用真实 Edge，预置旧 IndexedDB 内容，登录清理且无自动 pack 下载；本人明确点击三次均收到受控合成空壳（注销后第4个 pack 请求被拒）；本机伪 Ollama 同轮 shy / random2 经 #240 实际提交，声段返回静音 WAV，测试分析器注入的非零数值经真实 mouth 消息到 sandbox，Esc 服务端收取消，face neutral / motion none / mouth0。进入私密即时卸载，退出不自动载入；服务端撤回角色 lease 后轮询卸载；重新授权、退出清除。外部请求0、JS异常0、付费0、真实模型0、真实角色文件0。浏览器统计字段由初次 pack请求总数4更正为3个成功授权及1次拒绝；现场断言当时已分别核实。
- 体验说明：[日用网页的组件记忆预览](../日用网页的组件记忆预览.md)。默认启动器仍合成无角色，不能把空壳测试当作实际 Cubism 渲染、口型声学准确度、角色外观、实体手机或真实本机生产验收。下载至个人浏览器的内容不可承诺物理可回收，仅证明本候选的 viewer/缓存清理与短租约失效。

## 断点与下一步

#254 已完成，#253/#255已知共享文件可按主控互斥安排接线。真实个人角色包仍需本人明确授权路径、精确摘要、实际角色资源与许可和实机播放验收，正式持久/跨设备部署与主控切换门禁另行确认。主控登记索引、整仓回归和下一候选冻结。本轮未读取真实角色资源、部署、外发或调用付费模型。