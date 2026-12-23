# 2026-12-23 · 第四轮独立成品候选

状态：已完成

## 任务与基线

- Dot，feat/plan-history，HEAD 9e25e5d，接续 #137–141；原 #136 与既有冻结包不变。

## 改动与决定

- #142 继承 #136 允许列表，增加证书工具和独立 AMF2 版本化候选。正常 AMF1 服务默认不迁移、不转发新协议；局域网显式来源与证书核对，PC 预取、Web 文件。源包不带私有资产和数据。

## 验证与限制

- 临时空槽 #142 已通过原功能、LAN 来源精确核对及地址证书内存握手、新控件检查。包安全专项 Windows4/4。实际 #136 拒绝 AMF2 新数据库、AMF2 拒绝同名 AMF1 临时库，Win/WSL 皆通过并核对字节未变（`research/clients/web_amf2_old_slot_probe.py`）。已冻结 `build/product142/a37300544fb85a82/Amadeus-Product142-Code.zip`，1494926 字节，123 源码/说明文件及清单，SHA-256 `a37300544fb85a82e6fe59a3d392aeb153c194d6ca211376357e663aebdd942e`。Windows/WSL 独立再构建逐字节一致、空槽实际 HTTPS + AMF1 合成媒体 + LAN 内存 TLS + AMF2 临时撤回测试通过，真实旧槽双向拒开及字节核对复验通过。旧 #123/#129/#136 独立文件 SHA 未变。

## 断点与下一步

- 冻结及空槽独立验收通过。整仓回归由 #137 统筹。无真实模型、网络、部署或信任库改动；任何后续源码修改均用新包，不覆盖 #142 审阅清单或 ZIP。

- 初版完整浏览器回归发现真实竞态，见 [#143](2026-12-23-143-proactive-list-race.md)，原 ZIP 与初始 review 不变。修复后另用 `deploy/product142/review142-r2.json` 冻结 #142/r2；ZIP `build/product142/1913cb93db9eac96/Amadeus-Product142-Code.zip`，1496417字节，SHA-256 `1913cb93db9eac9600f3cd9f6f73f2d32fa2a75e147983281648f37ed8f33d0a`。Win/WSL 独立构建与空槽启动通过；新旧两栈完整真 Edge 相同乱序验证通过。推荐后续只用 r2 作成品候选基线，不部署旧初版。
