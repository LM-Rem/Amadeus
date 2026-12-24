# 2026-12-25 · 可信原位代码升级入口 #333

状态：已完成

## 任务与基线

- Dot 与四路 gpt-6.2-astra ultra，feat/plan-history，HEAD cb2dc4a，承接 #332。继续既有项目离线开发目标，实际正式#321、新原生状态、旧原件、凭据、证书均不动。

## 改动与决定

- 补齐可信旧/新槽与配置的严格差异验证、新旧启动信任选择及断点处理、机主单次恢复会话签发、合成端到端验证。
- 不新增或降低实际授权，不启动真实服务，不重造原账本，只有当前源代码/合成测试可改。正式部署前独立批准。

## 验证与限制

- #332冻结离线包C271E803…，Windows/WSL各专项已过，核心仍无实际可信 host。

## 断点与下一步

- 并行实现与审阅，优先做到生产前可信切换入口与否定/断点测试，不在真实用户材料运行。
- 严格旧/新安装对比helper已实现，Windows合成5/5，固定配置仅许可release及新grant/enrollment公文路径等必要变化；原始字节、冷审、选择、转换和能力/身份等不许变更。固定选择器须以独立owner签名承诺旧新pin摘要，不把unsigned JSON当授权。其他三路仍继续。

### 双签批与运行期切换门禁（阶段性）
- 独立离线签发初次 Win/WSL 各5/5；签发包分别绑定新登记（仅必要）、新 grant、transition、两节点固定 pin 的独立机主批准。
- selector 第一阶段合成7/7、host 冷收据/apply/收据复核 WSL 2/2，仍不开放 run。双端节点回执须各自签署实际 applied_ms，历史授权仅在已认证签名时间核验；当前新 grant 仍按实时时钟核验。原运行入口需在既有 OS service lease 内再次核对当前位置、native 与单调 peer ledger/floor，在任何监听开放前完成。
- 包验收初版 Windows 4/4；明确许可四项新增与唯一必要替换 web_component_operator_entry.py（实际 lease 门禁）；全部通过后再严格冻结新旧字节差异。实际正式数据、证书、托管凭据不变。

### 冻结结果与现场边界
- #333 Windows 和 WSL 独立重建逐字一致，303载荷，3790094字节；build/product333/4735b2a5c5cff447/Amadeus-Product333-Code.zip SHA256 4735b2a5c5cff447cead373c8d61674917f4f0f4b90a6501a987d2d58624f266；deploy/product333/review333.json SHA256 6d3504c490d266699980aee3fb55012f114c6b888397887042274d6ac3f7df31。旧#332冻结来源全部保留，仅四新增及唯一明确entry替换；两平台独立验槽通过。
- install Win/WSL5/5；sign Win5/5+历史隔离复验1/1，WSL最终5/5；host Win/WSL2/2；selector Windows22项联合与实际回环1/1、旧入口拒绝复验1/1，WSL最终10/10。真实合成双账本分别签收据，双端实际OS lease、签名mTLS监听、HTTPS首页200及匿名401；模拟冷批准过期而现行新grant有效时重启通过。外层合成安装ACL、凭据及已对齐原生同步不等同实机。
- 四路交接：333-install-review、333-sign、333-release-host、333-selector、333-package 均为本轮离线证据。真实#321与正式数据不变，deployment_ready=false、startup_granted=false。尚缺低交互实际安装准备和阶段编排，另进#334；正式服务需本人许可后再处理。
