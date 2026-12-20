# 2026-12-20 · P9 服务端独立撤销丢失手机

状态：已完成

## 任务与基线

- Dot 子代理；`feat/plan-history`，HEAD `92eef11`。前序 [#75](../../handoff/2026-12-20-75-p9-private-device-bundle.md)、[#76](2026-12-20-76-p9-private-device-wifi.md)，保留全部并行修改。
- 手机认证撤销不是预约撤回。此前私域服务固定两个证书；用户现场服务已关，本次没有读取、启动或更改它，不触碰真实档案、设备或 WLAN。

## 改动与决定

- `build/p9-private-lifecycle/Amadeus-P9-Private-Lifecycle-Delivery.zip`（SHA-256 `62d6dc069f53a1552983505fa1e3ca709e7ac474269cbac5604d0a13d3107747`），[操作说明](../../P9-设备撤销试点.md)。新工作区，停服排他租约、已核对手机证书摘要、持久撤销；原桌面保留，幂等，缺文件、错账本或改策略时拒启动。旧版不识别此工作区。
- `build/p9-private-replacement/Amadeus-P9-Private-Replacement-Delivery.zip`（SHA-256 `e61f97a1cce9c174ac99cc97bf36e9c4a1af7c924d7fbd96a64c1be952d89220`），[操作说明](../../P9-设备换机试点.md)。这个更完整的版本必须事先从新工作区准备，并保留同一个合成账本：停服撤销旧手机后才能看并确认新申请；历史设备证书或同一旧手机密钥不可再批；回包重取返回相同公开字节、不重新发证；变更来源仍要求明确批准。Android v5 不变，无 P12 或口令，私钥不移动。
- 授权和预约用各自的本地 SQLite 状态。备份/检查恢复仅处理合成事件，不带设备授权，也不能提升为运行服务；不支持管理员手工回滚整个认证目录。v3 不能运行 v1/v2 试点，v1/v2 也不能读取它；如果旧版已有身份，使用新版本需单独建立新的试点，不自动迁移。
- 主实现 `amadeus/p9_private_lifecycle.py`、`amadeus/p9_private_replacement.py`、`tools/p9_private_replacement_setup.py`、`tools/build_p9_private_lifecycle.py`。两包离线准备/审批入口，不改日常 Pocket、USB、默认、原候选和现场证书。

## 验证与限制

- `research/clients/p9_private_lifecycle_isolated.sh` 从实际撤销 ZIP 在已装 WSL 使用无默认路由的临时网络命名空间。实际 v2 mTLS 两角色、服务在线拒撤销、错误签发摘要拒绝、离线幂等撤销、两次重启后旧手机拒绝而桌面继续修改/撤回、丢失授权文件拒启动、恢复副本不可运行、过旧数据快照拒绝，全部通过。
- `research/clients/p9_private_replacement_isolated.sh` 从实际换机 ZIP 用两张临时虚构证书；未先撤销、错确认和退休密钥重签均不能批准。新独立角色在同账本接续 D+7 → D+5；桌面读取正确，旧角色没复活。可重取相同公开回包；再次撤销和重启后两旧角色仍拒，回包不能反开权限；实际 mTLS 通过。未访问实体设备或外网。
- `python -B -m research.clients.p9_private_replacement_windows_smoke` 验真实 ZIP 中的 Windows 离线初配、撤销、审查与换机预检，全程无监听。相关回归 9 项通过，168 份文档及 66 项决策检查、Git diff check 通过（既有 CRLF 提示）。未因纯工件变化重复全量或 #76。
- 本轮没有再做实体 Android 换机、电脑关机＋手机移动网、生产云或真实资料恢复。此前 #76 验的是同版 APK 的单回包实际 Wi-Fi 流程，而非本轮新服务器的实体换机。

## 断点与下一步

- 自有隔离测试均退出，临时证书与命名空间清理，无运行中服务。保留用户实际 #76 接线及旧候选原样；未提交、未推送，未改变网络系统配置。
- 若用户要验证实体换机，需要实际可操作的另一台手机或一个由用户同意的隔离 Android 测试身份，亲手生成新申请、核对回包并同步；不能用原手机密钥假装更换。关电脑的移动网故事还需要用户可授权的独立主机及既有受控网络。无需购买或发送密码，不自动安排真实现场。

