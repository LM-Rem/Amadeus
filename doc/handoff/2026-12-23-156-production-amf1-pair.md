# 2026-12-23 · #149 正式 AMF1 配对与普通历史同步

状态：已完成

## 任务与基线

- Dot，feat/plan-history，HEAD 9e25e5d，接续 [#155](2026-12-23-155-ssh-cross-host-replica.md)。15:50 用户明确同意准备正式配对和已有普通历史同步；新增专用电脑本地库，不碰旧库、不传私密/口令/API Key、不改 AMF2，原 HTTPS 不增公网端口。

## 改动与决定

- Windows 新专用目录 `%LOCALAPPDATA%/Amadeus-PC-Production149` ACL 当前账户/系统/管理员；独立 `state`、`node-tls`、`ssh`、`browser-tls`、冻结 `slot`。专用 Ed25519 私钥本机保留，复用以前核验的 ECS 主机公钥 pin，不复用管理 SSH 私钥。云节点私钥在 ECS `/etc/amadeus-daily79/replica149` 生成且不离开 ECS；只将公开 CSR、证书与专用 SSH 公钥传送。365日 mTLS 双叶、单独 CA，签名 CA 私钥临时生成后清除；云叶 pin f36020869eac2acc94bc9f767c7f919759727b584f58fe39e834548441153f6c、PC 叶 pin 2cb81e676b1d1e4115ad024c5a96a33f55657de8302e528d270957bacc7ad715。
- ECS 新系统账户 `amadeus-sync149`，authorized_keys 限公钥及 `restrict,port-forwarding,permitopen=127.0.0.1:19855`；独立 SSH Match 配置 `/etc/ssh/sshd_config.d/91-amadeus-sync149.conf`：认证仅 publickey、AllowTcpForwarding local、PermitOpen 唯一回环端口、PermitListen none、MaxSessions 0、禁止终端/代理/X11/密码，ForceCommand nologin。`sshd -t` 通过；root 生效配置全文散列不变才 reload；管理连接仍正常。专用账号公钥认证成功但命令会话被拒；实际尝试转发其它回环端口被服务器 administratively prohibited 拒绝。
- 云独立槽新增 `launch149-paired.py`，配对监听与原日用服务共进程，通过 `40-replica149.conf` 增加精确 19855 bind 与独立节点 systemd LoadCredential，原 egress、用户、状态、原 API/浏览器 credentials 不变。第一次停机冷备 `/var/backups/amadeus-pair149.gMyAtZQ6` 成功，但节点 TLS 的 `regular()` 拒绝 systemd 凭据目录所有权，自动退回原未配对 #149，原 HTTPS 恢复。保留首次失败启动器。修复仅把三份独立节点材料及浏览器**公共证书**复制到 `/run/amadeus-replica149` 服务用户0700私有临时目录，节点私钥0600、不复制浏览器私钥/Key/口令，不放宽任何 ACL；同一进程先 `open_live_service` 再 `mount_cloud`。
- 第二次重新停机冷备 `/var/backups/amadeus-pair149.eQ3KoUuN`（root0700，7文件逐散列、4 SQLite integrity_check、AMF1 未绑定水位37），正式启用成功。127.0.0.1:19855 唯一绑定，公网入口/原 TLS/匿名拒绝正常，节点匿名被拒，现有 IPAddressAllow、NoNewPrivileges、ProtectSystem 未放宽。真实数据随后授权才传，不得将任何旧冷备直接灌回已配对当前状态。
- 新 `Amadeus-PC-Synced.cmd` 与 `tools/pc_sync_entry156.py`：本机专用配置只保留路径、端口、主机和公有 pin；不保存口令，启动由本人输入。校验原冻结 ZIP 和已安装槽逐文件，不进行云 API/发现/拉模型。独立受限 SSH `-F none`、严格主机 pin、专用 key、回环端口，断开按有限退避重连，退出仅关闭自身 tunnel。默认本地 F1，可选 `--local-asr` 明确启用。`--check` 检查槽和身份，`--sync-check` 仅临时同步及计数，无浏览器或生成。

## 验证与限制

- 起始云同步账本 metadata：cloud、peer 未绑定、head_floor=37、in/remote/confirmed=0，未暂停；现有 SSH/云/网关 active。原 19855 未监听。真实第一轮：专用 SSH 转发+双方叶指纹验证，已授权新库接收 37 云事件、local_head 0、remote_head 37、pending 0、synced、peer bound。云端 metadata 确认 head_floor 37、confirmed 37，PC in_floor 37、remote_head 37，同一双方水位，未打印/读取普通正文。再次启动 `Amadeus-PC-Synced.cmd --sync-check` 实测成功，received=37、local_head=0、pending=0、synced；退出自动关闭该 tunnel。0 API。真实业务服务仍 active，未启用 AMF2。

## 断点与下一步

- 16:00 用户进一步允许日用浏览器 CA（365日，SHA-256 5c347746501d5707769906a1c1d870540e20a4fa6d8dee77106d8d484e834c1b）仅导入当前用户 Root（thumbprint D1AA1D522D731C1D126E52782861BE434E09F86D，到期2027-12-23）。已导入并启动 `Amadeus-PC-Synced.cmd` 交互窗口，用户设置独立口令；16:09 确认电脑登录、有云端历史、PC 新增合成日程云可见，16:11 确认云改期、PC 删除后云端消失。真实生产普通双库首次配对/双向日期/删除实体验收完成。 16:16 再核对聚合账本 PC local=2/received=38/confirmed=2，云 head=38/in=2/confirmed=38，全部互认无积压；未读取原文。不代表 AMF2 问答删除与真实断电已验。
- 日用服务及正式配对继续运行；用户反馈独立 PC 的工程文本界面与云端前端差异过大，明确要求几乎一模一样。在最后日程验收后统一 Web 视觉与核心控件，保留本地离线/同步及原云端界面，不直接热更生产。
