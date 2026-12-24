# 2026-12-24 · 已启用双端槽的原位前向升级评估与核心 #332

状态：已完成

## 任务与基线

- Dot 子代理，feat/plan-history，HEAD cb2dc4a；接手时 19 处未暂存修改、477 项未跟踪（含其他代理工作），不提交或回滚。
- 承接 [#331](2026-12-24-331-real-internal-start.md) 与 [#320](2026-12-24-320-forward-renewal.md)。先核对设计，然后按追加授权完成独立前向核心及合成测试；无真实数据、密钥、部署或服务操作。

## 改动与决定

- 完成[双端内部运行槽前向升级方案](../双端内部运行槽前向升级方案.md)，列明两端当前状态收据、专用同身份 release-transition、既有凭据复用、独立新槽、原位前向重绑与恢复矩阵。
- 核对 #320 的同身份、已同步 native.initial、TLS 变更或授权到期延长的硬条件，和 #282 写一次 pin、#288 初次 PREPARATION、#280 profile/账本间的不同绑定。运行包变更不属于现有续期范围，不伪造续期需求。#320 原模块未修改。
- 核对 #316/#317：首次准备计划与实际托管凭据的作用域不同。同一主机、SID/服务用户、身份和保护范围下可设计复用原托管凭据，不重新创建身份或要求用户重新设置日用口令；需可信宿主入口再验证。
- 新增 [web_component_formal_release_transition332.py](../../amadeus/web_component_formal_release_transition332.py)，专用签名格式、范围、节点冷收据、新旧包 SHA、原新 profile 以及配置和 evidence 绑定；两端必须仍同身份/pair/epoch/目的/TLS/原窗口。两端 native 同步且原登记初始水位未变可沿用原 root 签件；有新写则签仅换当前已同步 initial 的新登记。独立 owner 审阅签名不可复用旧 #320 签名。复用原 #320 OS lease 与现有账本主副两库附加事务；仅换 binding、seq+1、retained 不降，精确重试 no-op，不修改原生三件。无需 root 重签未改变 initial 的情形已合成实测。裸 SHA 不提供版本顺序，未来 trusted selector 必须持久化代次/旧包退休限制。
- 新增 [test_web_component_formal_release_transition332.py](../../tests/test_web_component_formal_release_transition332.py)。原包、旧候选准备证明、实际固定 pin 与所有正式数据/渠道均未操作。已通知主控统一登记索引；无本任务后台进程。

## 验证与限制

- 实查 `deploy/product321/review321.json` 的297项，有 #317 阅读器而无 #320 核心或 CLI；检查 #282/#288/#280/#320 安装/运行/迁移前置条件，以及运行 credential payload 字段。
- Windows `D:\Code\Python\python.exe -B -X utf8 -m unittest tests.test_web_component_formal_release_transition332 -v`：最终 3/3，29.380s。WSL `TMPDIR=/tmp python3 -B -X utf8 -m unittest tests.test_web_component_formal_release_transition332 tests.test_web_component_formal_renewal320 -v`：最终 5/5，2.994s。最初两个测试的假设有误（无业务写的 mTLS 未必使账本序号增加、节点顺序 cloud 优先），仅调整合成测试后通过，没有降低实现约束。
- 真正回环 mTLS：沿用原根登记、两端原账本 CAS、单侧未迁关闭、旧 profile 拒绝、原生/文件身份未改、两端互证后仍见原文；已产生新写和撤回的另例保持旧撤回、已推进序号+1、拒绝旧初始状态。负例含错误签名域、不同请求、错误包/配置、签名篡改、retained 更高、延长/缩短窗口、换 epoch、未来回执、超期、lease 占用、旧写者 fence、torn floor、缺件和旧收据后新的原生变更；不创建缺失库。
- 新核心源码 SHA256 `891403813b7c543cfb184021f0be1603b4e0d457161c86ec5f9a441ba3d4e6e6`；测试 SHA256 `9ae2fbbe2073b790216adb4be63c99d309eb93a9efc3c3347a38a296e2204a2b`。已交主控冻结源候选。未跑整仓单测；本子任务没有打包、真实部署、真实端握手、证书导入、登录。
- `tools/check_docs.py` 首次仅报告同批两个交接未登记；已通知主控，索引由主控统一登记。阶段性 15 个相对链接独立存在性核对通过，新增链接由主控最终文档检查。

## 断点与下一步

- 本阶段仅离线核心及测试完成，非正式升级工具。仍需真实 #282 新旧固定可信槽及 generation、准确安装/evidence/旧 PREPARATION 继承、双端可信 capture/apply、选择器状态、半迁接超期后的审核恢复及主机权限验证。不能直接在真实双端调用底层库。现有 original profile 已经真实跑过，不能重建数据或从旧副本覆盖。无真实状态或用户操作。
