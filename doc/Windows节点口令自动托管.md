# Windows PC 节点随机口令自动托管（#316）

机主只需记住平时日用登录口令，以及**独立离线恢复/授权**所用口令（见 #315/后续正式机主流程）。PC 自用节点的 Ed25519 私钥另由高熵随机口令保护，不再让人额外记住它。

这是待审核安装方案。本轮只在 Windows 当前用户下使用临时合成节点及实际 DPAPI 测试，未访问真正 PC 密钥、原日用凭据或服务。实际创建需单独批准。普通原版身份仍可用，绝不自动重加密或删除。

## 1. 先选新节点，通常不需要再输旧口令

此前准备但**尚未登记到正式 enrollment** 的 PC 身份可原样保留。用最新已核冻包的受信代码、实际已独立核对 SHA 的 OpenSSL，并由今后运行 Amadeus 的同一个 Windows 用户，在已验证私有 ACL 的父目录下执行（目标目录全新、不能存在、必须在项目和管理员代码根之外）：

```text
python -B -m tools.component_pc_managed316 create --new-identity <全新本机私有身份目录> --openssl <已核对绝对路径> --openssl-sha256 <已核对的SHA256> --confirm-private-managed-pc
```

生成三份本机文件：`public.json`、随机密语加密的 `private.pk8`、Windows CurrentUser DPAPI 加密的 `managed-node.dpapi`。口令使用系统安全随机源（48 随机字节、64 ASCII 字符）；只在内存和 OpenSSL stdin 传递，不进参数/环境/日志/终端，不落明文，不打印。本机 DPAPI 包还完整绑定 Windows MachineGuid 的内部 hash、身份目录绝对路径、PC role、authority/domain/SPKI、公钥文件字节摘要及被加密私钥字节摘要。成功输出只包含公开 role、authority/domain、SPKI 指纹及状态，不输出随机口令或机器 ID。

只交出**公开**身份给机主签发端；不将 `private.pk8` 或 DPAPI 包复制到 ECS、聊天、仓库。当前用户和其他用户/LocalSystem 的 DPAPI 不共用，实际调用由原日用身份运行。管理员可审核路径和公开指纹，但不要切换成另一账号创建。失败的半成品新目录不自动重建；原身份不动，重试以另一新目录进行。

若原 PC 身份**已正式登记而且必须保留相同 cryptographic identity**，才用明确的迁移命令：

```text
python -B -m tools.component_pc_managed316 migrate --old-identity <原已保护PC身份> --new-identity <全新私有身份> --openssl <已核对绝对路径> --openssl-sha256 <已核对SHA> --confirm-private-managed-pc
```

只问一次原 PC 节点口令（不是离线根/owner recovery 口令）；在已核 OpenSSL 的加密输入、加密输出转换再次核实际公钥。原 public.json **字节不变**，authority/domain/SPKI不变；新目录的 private.pk8 仍为加密 PKCS8，新随机口令只存 DPAPI。原文件逐 SHA 保留，更不会被覆盖或删除。身份目录位置的变动仍影响已签安装配置的 path/SHA，不能凭相同公钥就跳过 formal setup/review/boot grant 的重新核对与签发。现阶段未登记身份优先使用 create，无需再问原节点口令。

## 2. 正式 bind 只输入日用浏览器口令

按 [#282 正式安装](双端内部日用入口与信任安装.md) 和 [#305 操作编排](正式双端切换操作编排.md) 完成实际已批冷备、新候选、独立公开根、enrollment/owner boot-grant；安装配置 `device_identity` 必须是上述实际已签的 PC 身份路径，不能让 HTTP 或用户应用自报另一个身份。

使用固定受信启动程序并明示：

```text
python -I -S -B "C:\Program Files\Amadeus-Control282\component_control_boot282.py" bind-pc-managed-credentials
```

入口在已验证机主正式 enrollment/grant、真实配置摘要、已签 PC 公钥/路径后才会调用托管器。当前用户只输入同一个日用浏览器登录口令并重复确认（至少16位）；不问原PC或随机节点密码、更不问离线 root/owner 口令。现有应用目录 `%USERPROFILE%\AppData\Local\Amadeus-Control282\credentials-<epoch>.dpapi` 采用原 `scope,secrets` 字段加明确 managed 版本标记，新包不覆盖已有 epoch。原普通 `bind-pc-credentials` 仍只用于旧未托管身份；如果该路径存在 managed-node 记录，拒绝旧的双口令流程。首次串流、模型、QQ 或退款/付费并非此命令批准。

启动 `run-internal` 或已独立审签的正式功能模式时，读取节点与登录凭据再次核当前机器绑定、签明的 actual key/public/路径/SHA、DPAPI 内包与运行包的同一随机口令，交给既有 `EncryptedIdentitySigner` 和浏览器 login，不另产生新签名角色。旧 DPAPI schema 以严格字段集合识别；无法解析、新版本标记错误、缺托管记录、wrong owner key 或错机器立即拒，不能静默降级为旧包。不会从环境变量找秘密。

## 3. 离线与故障边界

- DPAPI 是本机当前用户托管，并有内部独立机器绑定。不同机器/用户、重装或资料迁移可能无法解锁；文件复制不是恢复方案。实际 DPAPI 文件必须留本机。测试验证是真 Windows CurrentUser 加密解密、错机器 hash 明确拒及实际双端合成签名，不是已经试过真实另一台机器。
- 节点的随机密语不要求人记忆，也不作为离线恢复口令。真正丢失机器/用户 DPAPI 时，保留可恢复的新旧状态、水位、见证及收据，由机主使用**独立离线授权**重新核准新身份/配对。不能删除账本/重置两端回退水位获得启动，不能拿已经失效的公开证书猜解随机口令。
- ECS 的节点随机秘密使用独立 #317 systemd 加密托管，仍只记同一约定日用登录口令。原 #305 首验单元示例中的两个旧 credentials 不是 managed-317 新文件的名称；正式启托管应以 #317 新版模板及明示 marker 为准。任何方案都不将 offline root/owner 密钥部署到工作节点。

