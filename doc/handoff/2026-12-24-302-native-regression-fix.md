# 2026-12-24 · 原生整仓末两项回归审计 #302

状态：已完成

## 任务与基线

- feat/plan-history cb2dc4a；主控原生 Windows 整仓 2212 项：2140通过、70跳过、1失败、1错误，确切日志 `build/verification/native297-20261224T182153.log`。两项分别是 #287 旧源码允许表拒演进 #290 新导入、#225 偏好审核授权收回后答复仍有效。本轮只复现并纠正这两 suite，不改变其余 #293/#294/#295 等工作区修改、不重跑整仓，实际记忆、用户文件、正式服务、SSH、模型、外网及付费均不接触。

## 改动与决定

- `tests/test_web_component_joint_acceptance287.py`：旧 #284 source-attestation 测试从重新 `assemble()` 演进工作树改回独立存在的已审核源码包 `build/product284/27445d1424761972/Amadeus-Product284-Code.zip`，固定外部 SHA `27445d142476197250d1a1282f33f85706410908861f12f74a0dd63a24e90ccf`，用 #284 原 verifier 核内 manifest/全部成员/哈希/规范归档，临时抽取后实际 `python -I -S -B ... attest-slot`；确认未批准启动，增加一个未列名源文件仍拒绝。缺历史包时具名 fixture skip，存在但哈希不符则失败。没有重钉旧审阅或修改构建 allowlist。
- 另两个实际联合流程使用独立已审核 #301 源槽 `build/product301/975a7e01d94ea4c3/Amadeus-Product301-Code.zip`，固定 SHA `975a7e01d94ea4c3190f48813ca8819a8b5a2e7f4a81c8a902ee36af17a7cded`，其 verifier 及真正 bootstrap attest 先通过；控制程序（冷备、全量合格选择、原路径隔离、#288重演装配、签权）也在 `-I -S -B` 临时槽子进程执行，而非将 checkout 与历史组件混合，所有 first-party origin 复核；两个真正 mTLS/HTTPS 节点从同一源码槽启动，保留此前合成对话/日程、固定端口两次进程崩溃恢复、撤回无复活、旧QQ四账本与1/16计数保持、篡改栅栏503等行为。测试浏览器使用小型独立HTTPS client（不依赖未打包的 #213 research helper），不降低登录、TLS/CSRF、共享界面的验证。
- #225 实际依赖诊断：原测试问偏好时显式 `query=拼图`，#275 具体原文证据优先导致实际 prompt JSON `kind=检索到的原文`，答案 native `sourceRefs` 有原 user、没有 grant。收回未使用的 grant 后 grant invalid，独立原话与回答依然 eligible；再撤回原话则答复 invalid、trace 清除、该轮独立提问仍 eligible。因此不是撤回漏洞，也不应将撤回审核变成撤回原文。相同问句检索词留空时实际 prompt `kind=有据已审核历史原话`，真实 `sourceRefs` 含 grant 和原 user；收回该 grant 后答复确实 invalid，原话/独立提问保留、旧 trace 清除。无生产失效规则改动，未通过修改预期掩盖错误。
- `tests/test_web_memory_lab225.py` 针对真实HTTPS在上述两分支中分别解析实际 JSON evidence、断言 native sourceRefs 是否包含被收回授权、grant与原话状态、独立提问及答复实际变化、旧trace与撤回原话不再返回。`doc/下一代记忆本机实验室.md` 明确检索词留空的授权路径与显式原词 raw 对照，实验室用户不会误把独立原文支持的答案当授权派生。原 TLS/Origin/CSRF、工作记忆、忘却资格、日程和复位检查均保留。

## 验证与限制

- 原两套复现：Windows 4项（1失败+1错误+2POSIX跳过，4.078s），WSL 4项（1失败+3因同旧allowlist错误，8.205s），与主控原生完整日志一致。
- 修正后的 #225 `python -B -X utf8 -m unittest -v tests.test_web_memory_lab225` Windows 1/1（4.424s），WSL 1/1（1.303s）。先使用一个独立临时合成 Lab 直接核 native 实际引用和两种撤回的结果，再以现有真实TLS HTTP用例重复，包括权限撤回后独立 raw 的后续真正原话撤回、答复失效和 trace 清除。没有真实模型，不将合成结果冒称自然对话准确率。
- 修正后的 #287 `python -B -X utf8 -m unittest -v tests.test_web_component_joint_acceptance287` Windows 1通过/2POSIX跳过（1.619s），WSL 3/3（11.250s），其中完整联合流程在同一个真实已冻结 #301 源槽运行，旧 #284 的额外源码拒绝仍由其实际 bootstrap 验证。未更改已冻 #284/#301 的代码、review 或哈希。
- 这是对原整仓两项确切残余失败的当前专项复验，不把历史整仓 2212 全量重新标为已运行/通过，不声称正式服务器、真实双域、Windows ACL 或真机已验收。

## 断点与下一步

- 两 suite 的4个实际用例均已完成跨平台指定范围；仅测试与实验室说明变动，无生产源码、真实数据/模型/服务、发布、提交或推送。所有合成进程使用各自私有临时目录，正常清理。交主控汇总原全仓日志与本轮残余专项修正；不继续重复整仓。
