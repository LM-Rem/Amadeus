# 2026-12-24 · PC 节点凭据自动托管 #316

状态：已完成

## 任务与基线

用户希望只记日用登录口令及独立离线恢复口令，不再记每台节点随机秘密。承接已准备但尚未正式登记的 PC role，优先新建隔离候选，保留原身份。需要保留既有 enrollment 的 cryptographic identity 时另提供可选一次迁移。仅代码和合成临时数据；未创建真实节点、读实际口令/密钥、动现网服务、连接模型/QQ/付费。#317 负责 ECS 独立 systemd 凭据。

## 改动与决定

- `tools/component_pc_managed316.py`：明确 create 新独立 PC 节点目录，安全随机48字节（64 ASCII字符），生成加密 PKCS8，Windows CurrentUser DPAPI 加内部 MachineGuid hash；绑定本机实际 node role、authority/domain/SPKI、绝对目录路径、公钥/加密key SHA，不落明文、不输出/传argv/env/跨机。仅一次明确可选 migrate：OpenSSL stdin 两行（旧解锁、新加密）只输出加密 PKCS8 到程序内存；复核相同公钥、原公开manifest字节及原加密私钥保留。失败保留原文件，不清理/覆盖已有身份。CLI仅 create/migrate，不能由任意自报 scope 创建运行凭据。
- `bind_managed_runtime` 只在 #282 已真实核验根/owner enrollment/配置批准后调用，使用已有的日用浏览器登录口令（本人输入并重复确认）和随机 node unlock 组成明确版本 DPAPI 包。新增 `managed=amadeus-managed-pc-316-v1`；真正启动用 `validate_managed_runtime` 再核当前机器/当前用户 DPAPI、实际签批 key/path、原 key SHA、两包中同一随机秘密，再交原 `EncryptedIdentitySigner`/browser login。旧精确 schema 保持兼容；有新标记而缺实际记录、错 key/机器/路径、畸形/降级包均拒。离线根/owner/recovery 口令从不进入运行凭据。
- 按主控协调统一 shared 最小替换：`amadeus/web_component_operator_services.py` 为 PC/云统一传入已签 device_identity/expected_public_key/crypto，PC 显式版本分支，Linux 调 #317 exact marker/load（无marker且有 managed active 文件拒，不自动回旧）；原明确未托管的两文件方式也委托同一严格 ACL/只读 systemd loader；`amadeus/web_component_operator_entry.py` 新 `bind-pc-managed-credentials` 及原 run 传真实签批身份；`tools/component_control_boot282.py` 明示 CLI。其余已冻功能入口保持。实际 PC 已有文件尚未登记不要求重新输旧PC口令。
- [Windows节点口令自动托管](../Windows节点口令自动托管.md) 记录机主执行的明确命令、旧身份保留和孤立身份丢失后离线授权配对边界。日用 DPAPI 不可当离线备份，也不复制私钥到对端。

## 验证与限制

- `python -B -X utf8 -m unittest tests.test_component_pc_managed316 -v`：Windows 原生 6项=5通过/1 POSIX专属跳过（117.375s），WSL 6项=3通过/3 Windows DPAPI专属跳过。真实 Windows CurrentUser DPAPI 临时节点生成、运行包解密与现有正式 credentials、真实 owner 已签 enrolled key 经新托管 signer 完成 native mTLS 双端 fresh reconcile；模拟错 MachineGuid hash、错签 key、缺启动已验身份、畸形/旧schema混managed均拒。旧未托管精准 schema 仍可用。OpenSSL真实两个平台加密→加密迁移核公钥/authority/domain/原文件完全不变，原密码错误不创目标。
- 这不等于两台实际物理 Windows 机器跨机测试；本机 DPAPI 与明确的独立机器绑定错拒，非Windows生产托管直接拒无替代。实际 Windows 用户目录ACL与配置仍必须获批核查；失去本机DPAPI后不能拿此包冒充离线恢复，需要机主独立授权新角色、保持真实见证/历史。
- 与 #317 的实际 systemd ACL 修复独立验证：共享入口已使用 managed marker/load，不将旧目录0700/文件0600假设套到真实 systemd 只读凭据挂载；#317 已以真实非root WSL systemd-run User=nobody 合成 fixture 核 0550/0440 root 带 named service UID ACL、只读挂载及错误权限拒绝，Linux7/7；shared 旧模式也调其 legacy_load，不以宽泛chmod替代。其专项及 #321 最终替换摘要由主控收口。

## 断点与下一步

待用户明确批准后在正式最终审定冻包中由实际 PC 日用用户创建新 managed PC role（不问旧节点密码，不动原身份）；公开新身份供机主登记签权，然后实际新安装完成才执行 bind。真实新旧服务与日用启动验收另批。原 PC/ECS 服务、当前 credentials 与已作公开身份均未被本轮触碰。

