# 日用 Web 业务库的停机备份与故障恢复

适用于启用 [日用 Web](../amadeus/web_daily_live.py) 的**单个 Linux 云节点**。本版仅在非 root WSL、临时目录、模拟数据和测试证书上验收；没有改线上单元、定时任务或任何真实数据。它不代替云与电脑同步，也不还原整台服务器。

## 保存什么

- 只把 AMF1 `cloud.db` 与配套进度账本 `cloud.db.sync.sqlite3` 作为一组保存。能还原对话、日程、事件顺序、来源与撤回状态。其他文件不会被读取或遍历打包。
- 备份内是两个独立的 OpenSSL CMS 加密文件（AES-256-GCM，RSA-OAEP/SHA-256 收件人）；不会产生明文归档。推荐使用**专用备份证书**，保管方离线保有私钥；不要复用 ECS 的 HTTPS 私钥、SSH 密钥或 API Key。实现使用系统 `/usr/bin/openssl`，目前实测 3.5.5，无 Python 加密依赖。
- 不带 `live_sessions.json`、`live_settings.json`、供应商 Key、设备令牌、证书、角色包、私密内存、旧版预算库或主动行为抑制/投送状态。恢复必须重新登录并核对提供商设置；默认不恢复或偷偷开启主动行为。已存在的老状态目录不覆盖。
- `latest119.json` 不是备份，必须单独保护；它保存本节点的身份、当前唯一运行目录、业务摘要和进度，不含对话/会话正文。**不能从旧归档生成新见证**。见证和加密归档的保存位置应在不同故障域；本轮只验证不同本机私有目录。

## 离线命令

先执行 `python3 -B -m amadeus.web_live_recovery --help`。下列变量均表示管理者**另行指定**的 Linux 本地绝对路径；不提供线上路径、不修改 systemd。不要在维护演练中使用真实资料。所有操作用服务所属非 root 帐号执行；父目录与工作目录归该帐号并设为 0700，输出目录本身必须全新；数据库、见证和私钥为该帐号所有且无组/其他用户读写权。证书可 0644。私钥传路径而非文本或口令；当前 CLI 支持受文件权限保护、无需密码输入的专用解密钥。不要为此移除已有私钥口令，请在独立值守/密钥装置支持前保留原策略。

```sh
# 只读；服务正在运行、输入不完整等情况返回稳定错误码。
python3 -B -m amadeus.web_live_recovery diagnose --state "$STATE"

# 仅首次：在已停止且已知健康的原主库上登记，WITNESS 是独立、空的 0700 目录。
python3 -B -m amadeus.web_live_recovery enroll --state "$STATE" --witness "$WITNESS"

# 每次原主库运行后：停机并确认是原主库，而非旧盘/复制库。
python3 -B -m amadeus.web_live_recovery checkpoint --state "$STATE"
python3 -B -m amadeus.web_live_recovery backup --state "$STATE" --dest "$NEW_BACKUP" --cert "$BACKUP_CERT"

# 试还原：SCRATCH 为专用 0700 工作目录。成功返回 encrypted_snapshot_verified，
# 不改原主库、见证或服务所有权；正常退出/拒绝时移除临时明文文件。
python3 -B -m amadeus.web_live_recovery verify --archive "$NEW_BACKUP" --scratch "$SCRATCH" \
  --witness "$WITNESS" --cert "$BACKUP_CERT" --key "$BACKUP_PRIVATE_KEY"

# 仅在明确要切换所有权时：还原到一个全新路径。旧运行目录自此拒绝再启动；
# 只检查备份请用 verify。restore 不启动服务、不修改线上配置。
python3 -B -m amadeus.web_live_recovery restore --archive "$NEW_BACKUP" --dest "$NEW_STATE" \
  --witness "$WITNESS" --cert "$BACKUP_CERT" --key "$BACKUP_PRIVATE_KEY"
```

`guard_live_start` 在首个数据库构造/服务请求之前、持有和运维工具相同的状态目录排它锁时执行。对于已登记主库，启动先写 `opened`，即使尚未产生新事件也不再把上一份归档当作“最新可切换”。停机后由操作者用当前**已知健康且未回滚**的原主库执行 `checkpoint`，同时检查身份、事件连续性与原有谱系、删除标记、SQLite 完整性及同步进度，生成新一代独立见证。此后归档/试还原/还原必须与见证的整组内容完全相同。还原会切换唯一受见证认可的主目录；新服务要以原身份另行配好凭据，旧 Cookie 不能复用。未登记的既有安装只做业务对库启动前检查，不会自动创建见证、停服务或改变其配置。

## 收到拒绝时

|返回码|含义与下一步|
|---|---|
|`live_or_busy`|服务或另一运维操作还持有排它锁。等本次维护停机后再做，不复制热库。|
|`business_pair_missing`、`wrong_pair_identity`、`rollback_watermark`|缺主库/进度库、不是同一节点、或落后于已确认进度。保留现场，找同一来源的完整对库；程序不会初始化空库“修好”。|
|`sqlite_recovery_required`|检测到 WAL、SHM 或 journal。不能删这些文件强行通过；在隔离副本由 SQLite 正常恢复并核对进度。|
|`newer_uncheckpointed_run`|已在备份后启动过服务，不能证明旧档包含最后一次撤回。如果当前原主库丢失，不能用旧备份冒充最新。|
|`not_latest_snapshot`、`older_or_diverged_state`|快照不等于最新见证、单库/双库回退或历史分叉。保留原件查找最新归档，不逆改见证。|
|`not_current_owner`、`missing_binding_or_witness`|该目录已经退役或独立见证缺失。找回受信的最新见证及指定主目录，不重新 enroll 旧副本。|
|`new_destination_required`、`unsafe_path_permissions`|输出已存在，或输入路径身份/权限不满足要求；不覆盖或就地还原。|
|`cms_operation_failed`、`sqlite_unreadable`|证书/私钥不对应、归档受损或库无法读。检查匹配的备份材料后重验，不输出原始错误、Key 或数据内容。|

## 明确不保证的事

- 这是**有独立可信见证的冷备**，不是连续日志、热备或零丢失灾备。主机在运行中全损时只剩 `opened`，不能证明新撤回已被保存，故宁可不给出可启动副本。若业务库、收据和独立见证同时被回滚，或管理者把旧盘当原主库重立见证，单节点不能自证最新；不能手动删除绑定来绕过。恢复后不要同时在另一个无见证的旧二进制上运行旧目录。
- 依赖单个可信本地文件系统及同机 `flock` 语义；跨机抢占、网络共享文件系统、异地销毁/时效、硬件故障、断电、容量极限尚未实测。每个业务文件上限 128 MiB，适用性须按实际数据量核对，非百万事件验收。
- `verify/restore` 在权限为 0700 的本地目录暂存解密文件（正常结束自动清理），建议使用加密磁盘；系统崩溃或不可恢复 I/O 错误可能留下需隔离检查的临时目录。历史加密归档不会自动物理擦除，删除和保留策略需管理备份各副本。
- Linux 原生工具；Windows 桌面归档、PC/Android 本地库、真实云恢复、自动轮转和长期运行尚未在此项验收。未获授权不操作 ECS。

复验：`python3 -B -X utf8 -m unittest -v tests.test_web_live_recovery119`。覆盖当前服务的回环 HTTPS 真实登录与日程写入、旧 Cookie 拒绝、新登录可读、旧目录退役、拒绝旧/损坏/带额外文件归档与独立试还原。不要把测试证书用于生产。
