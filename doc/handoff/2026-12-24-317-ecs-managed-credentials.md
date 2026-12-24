# #317 ECS 本机随机节点口令和 systemd 加密托管

状态：已完成

## 任务与基线

- 承接 #280、#282、#288、#305、#315～#318 双主人口令简化。核对仓库约定、相关交接及工作区。与 #316 同步共享 operator_services/entry/launcher，由其统一修改共同文件；保留其他代理修改。
- 主人只记日用登录口令 + 独立离线恢复口令；不记 ECS 节点自身密钥的随机保护口令。未访问真实 ECS、私钥、业务、现网或账户；无付费。

## 改动与决定

- tools/component_cloud_credentials317.py：当地生成64位十六进制 (256-bit CSPRNG) 独占节点口令、加密 Ed25519 PKCS8、公开身份及与身份绑定的 host-key-encrypted pending 文件；不要求提前知道 pair/epoch，不要求主人日用/恢复口令。只公开身份进入签发，不复制节点秘密。可重包既有加密云节点 key 到全新目录，SPKI/authority/domain 原样保留，旧私钥和原目录字节不动。此前有受保护的本机 pending 时当地解包；若明确选择遗留手工加密身份则允许一次当地输入已有旧口令；无法取得则保留旧身份、新建并重新签发，不新增需要记忆的口令。OpenSSL stdin 或两条匿名 pipe FD 接收口令，输出直接是加密 PKCS8，不导出明文私钥。
- 独立 plan-bind 审验实际 root pin、#280 enrollment/boot grant，核对最终 pair/epoch 和 cloud role/public key；精确摘要确认后 bind-credential 才当地解 pending、验证实际私钥的 SPKI，输入同一既有日用登录口令，生成绑定 scope 与身份的新独立加密凭据。不输入恢复口令，不重问随机节点口令。固定 root 控制的 /usr/bin/systemd-creds、--with-key=host、--refuse-null；加密后当地 decrypt 复核，不继承 host secret override、SSH 或秘密变量。秘密只过本机内存和匿名 stdin；不进命令行/环境/日志/返回体和明文配置。
- render-dropin 只渲染新密文 SHA 已确认的 LoadCredentialEncrypted=amadeus-node-317:<绝对密文路径> 片段，不安装实际 unit，不改 ExecStart、User、Group、其他凭据或启动任何服务。非 root service UID/GID 沿用既有身份，旧凭据不得与新 managed 模式并存。
- amadeus/web_component_systemd_credential317.py：正式只允许非root 从 systemd 提供的 CREDENTIALS_DIRECTORY=/run/credentials/amadeus-component282.service 规范固定路径/只读挂载加载新凭据，检查 marker 云角色、公钥及身份摘要、已签 scope、新旧冲突。#316 共享入口传入实际签发 device_identity、public key/crypto，沿用 #282 signer。不新增调用协议。
- 实测发现 systemd 凭据目录 root:root 0550、文件0440，group mode 表示 named service UID 的 POSIX ACL mask 而非 group 真正可读；旧 mode-only 会错拒。新检查严格解析 ACL：group object/other 的有效权限为0，named user 仅 root/当前实际 service UID，非 owner service 必须拥有该 named ACL，不允许写权限、symlink/hardlink；无 ACL 必须私有权限。真实只读 mount仍必需。legacy_load 旧固定两凭据用相同 ACL gate，拒新旧并存。
- 正式 CLI 只接受实际 Linux systemd 主机（拒 WSL/container 冒充正式主机）、root，秘密生成/绑定要求真实TTY。支持由主人亲自操作且已独立核验 known-host 的加密 SSH -tt 终端；ECS 随机节点口令不显示、不过SSH输出，不传给控制机。日用口令只在目标 getpass 提示直接键入，不在 shell/聊天/脚本/环境中传递；不把离线恢复口令发给 ECS。生产 host key 若不存在，由 systemd-creds 在明确获准的本机准备阶段建立，不能用 null/test key。

### 正式操作骨架（本轮未执行）

1. 核对既有 unit 的 User/Group/DynamicUser 与 id，固定非零 UID/GID；不用 root 日用。为全新身份设独占父目录 root:<既有专用组> 0710，组仅遍历；所有祖先要允许该 service UID 穿行且非管理员不能替换。单独增设 pending/active 父目录 root:root 0700。工具只逐个将**新**身份目录设原 service UID:GID、0500，新 PKCS8/public.json/marker 设原 UID:GID、0400；绝不递归改旧库或旧权限。
2. 受信真实 ECS TTY 准备（占位参数不是口令）：

    python3 -B -m tools.component_cloud_credentials317 prepare-node --new-identity <new-node-folder> --new-pending <new-pending-cipher> --service-user <existing-user> --service-group <existing-group> --openssl <approved-openssl> --openssl-sha256 <approved-sha> --ack-local-random-node

    明确旧身份重包另加 --old-identity <old-folder> --old-public-pin <reviewed-spki>；若有本机密封旧 pending 可加 --old-pending <existing-host-encrypted-pending>。只携公开身份参与 #280/#315 签发；离线恢复密钥保留在独立位置。

3. 取得实际签定 enrollment 与 boot grant 后核对绑定：

    python3 -B -m tools.component_cloud_credentials317 plan-bind --identity <node-folder> --pending <pending-cipher> --new-active <new-active-cipher> --root-public <root-public> --root-pin <independent-pin> --enrollment <signed-enrollment> --boot-grant <signed-boot-grant> --openssl <approved-openssl> --openssl-sha256 <approved-sha>

    python3 -B -m tools.component_cloud_credentials317 bind-credential <与上述相同的全部选项> --confirm-sha256 <owner-reviewed-exact-plan>

    第二条在目标 getpass 输入同一个既有日用登录口令与重复确认；随机节点口令由本地 pending 提供。全新路径失败不覆盖、不造成功标记。

4. 审阅而非自动安装 unit 片段：

    python3 -B -m tools.component_cloud_credentials317 render-dropin --active <new-active-cipher> --expected-sha256 <reviewed-cipher-sha> --service-user <existing-user> --service-group <existing-group> --new-output <new-review-fragment>

    通过 namei -l 和原 service UID 核对新 PKCS8/公开身份/marker 可读、admin pending/active 父目录不可读、原目录不变。明确批准后只合并新片段，删除原来的 node-passphrase/browser-password 两条旧 LoadCredential 项，保留其他合法项、原 User/Group 和 #282 bootstrap。不得靠 root 日用、chmod 644、导出秘密或 fake CREDENTIALS_DIRECTORY 解决失败。真实 nonroot 登录/验签/双端互证/退出/重启仍需验收；host key 丢失时用独立恢复授权重新绑定/签发，不将随机节点口令交主人保存。

## 验证与限制

- 新增 tests/test_component_cloud_credentials317.py。WSL Ubuntu 26.04 实际 systemd 259、PID1 systemd：最终 **7/7**，包括真实 OpenSSL Ed25519 改包同一 SPKI 且旧 bytes 不变、新随机 pending、已签 pair/epoch bind、错 host/name/身份/root/确认拒绝、真实 systemd-creds host encrypt/decrypt（测试 runner 仅指向独占临时 host key，生产路径禁止 override）。没有读/建 WSL 实际系统 host secret。
- 真实 WSL 临时 systemd-run synthetic unit、User=nobody/Group=nogroup 验出 0550/0440 named UID ACL 问题，修复后 strict reader 实测读取真实只读 credential mount 成功；额外同样临时 unit 两条 public synthetic legacy 凭据也成功。测试仅用明确非敏感合成 LoadCredential 内容检查真实 PID1 mount/ACL；host-key 加解密专项用独立临时 key，这是两组相关验证，不冒充 ECS LoadCredentialEncrypted 从安装到部署全链。临时单位 wait/collect 退出，没有装真实 unit 或改 SSH。
- Windows 2通过/5 Linux-only skip。WSL 还测 unrelated ACL、scope/marker/新旧冲突、#316实际共享 managed hook、SSH env 不进 crypto 子进程及 TTY/非实际主机拒绝。真实登录口令、离线恢复口令、业务/密钥均未读取；真实 API 调用0；真实 host 权限/常驻服务/重启待用户操作。#321 纳入新增 runtime 与工具；shared hook 由 #316 登记。

## 断点与下一步

交主控统一冻结 #321。真实 ECS 证书/身份准备、签发绑定、密文/原UID配置和实际 nonroot 常驻与重启验收仍需明确用户操作与授权。