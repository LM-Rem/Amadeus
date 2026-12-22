# ECS60 · 统一云浏览器独立运行候选

**此包不是公网应用，也不替换 ECS45。** 仅在另外获准后才将校验过的外层包上传目标 Linux 主机。无需域名、外部 API、用户真实资料或开机自启来完成本轮演练。不得用反代公开当前服务作为替代验收。

## 安装边界

1. 在一个新建、root 所有、0700 的目录中，先使用从独立交接渠道获得的整包 SHA-256 校验，再解压。冻结应用 ZIP 的 SHA-256：`816106f08da15cbaebafdf31f20252f43295291e11202c1d134aa2890721f3fe`；它含 61 个条目，运维包不改其字节。不要用 ZIP 内自带字符串代替独立校验。
2. Ubuntu/Python 3.11+、systemd、OpenSSL、ss 可用时，以 root 执行 `sh ./prepare.sh`。其拒绝覆盖同名目录、单位、占用端口或已有业务状态，仅登记两个专用单位：/opt/amadeus-unified60 与 /etc/amadeus-unified60。两个单位均无 Install 段，不 enable、不启动，不动防火墙。若中途失败，保留现场，查明原因；不要强删重跑。口令和自签回环证书均在服务器生成；不上传、分发、打印密钥/口令或在供浏览器使用时忽略证书错误。
3. 明确批准启动时，先 `systemctl start amadeus-unified60-init.service`，它用同一 DynamicUser 身份在空的专属 StateDirectory 建全新 AMU1 主库、同步侧车及 AMB1 计次库 `budget.sqlite3`（每日/每月各 1 次仅作为保护占位）。已有任何文件，初始化拒绝，不重置预算。常规启动从不初始化丢失的文件。新单位每次由 systemd 只读加载独立 root 检查点；存在备份后，旧水位、已知撤回不一致或日/月预算历史后退会拒绝启动。缺少检查点也不自动重建。检查点仍是本机运维信任锚，不抗整机连同锚一起回滚。然后 `systemctl start amadeus-unified60.service`。只监听 `https://127.0.0.1:18760/`；不启动节点 mTLS 监听或外网模型、无角色素材，关闭 /memory 以及其接口。进程剔除所有环境中的服务商和代理配置，代码入口固定用合成模型和音频。初期测试不会用掉额度。查看 `systemctl show amadeus-unified60.service -p ActiveState -p MainPID -p UnitFileState` 及 `ss -ltn 'sport = :18760'`，检查监听仅回环。调试/验证请求不可在命令行中展开口令或跳过服务器证书验证。
4. 重启仅执行该新单位的 restart，随后核对合成业务记录。完成即停止：`systemctl stop amadeus-unified60.service`，检查无监听、MainPID 为 0。程序非 root、无 capabilities，限制 AF_INET/AF_UNIX、全拒绝 IP 除 IPv4 loopback、无公网入站或外部出站，只读系统与单独状态目录。单元不实现正式 API 预算授权或数据迁移。当前证书仅 7 日回环演练，不是正式证书及续期。

## 停机检查与检查副本恢复

停机后在安装目录运行 `python3 -I -B /opt/amadeus-unified60/ops.py backup`。运行中的服务与维护争用同一个锁，维护遇忙即拒绝。它核对 AMU1 与同步侧车的身份、水位、撤回摘要、SQLite 完整性，验证另一个 AMB1 计次库的格式、政策、按日文字/TTS 累计及文件摘要；同时复制三个文件。只在副本自身重核成功之后原子替换 **独立于复制目录** 的最新证据 `/root/amadeus-unified60-anchors/latest.json`。不得从未经独立确认的旧归档“重新签发”最新证据。

`python3 -I -B /opt/amadeus-unified60/ops.py inspect --id <备份返回的32位ID> --into <单独不存在的绝对目录>`：只接受最新 ID、最新证据和逐字节一致的三文件，恢复为带 `INSPECTION_ONLY` 标记的副本；不覆盖现场、不启动业务。不带 --into 仅检查。旧归档、缺少预算、单独替换任一文件、存在事务侧文件或未停止源都会被拒绝。实际业务恢复还需新的运维授权、最新独立锚、停服与复验；本包故意没有覆盖活库的指令。备份和锚同主机不构成异地灾备。

## 仅切换代码版本

`ops.py stage --bundle <另行审核的兼容ZIP> --sha <独立已知SHA>`：仅认固定白名单格式，将通过校验的同一 ZIP 与其完整解包写入新的 /opt/amadeus-unified60/releases/<SHA>。不更新活跃版本、不运行任何新代码。已存在版本复核完整性，不覆盖。固定格式不同、需要状态迁移或运维升级的版本不能按这个流程更新。

`ops.py activate --sha <目标> --expect <当前>` 或 `ops.py rollback --sha <上一版本> --expect <当前>`：先停服务、做备份，然后执行，核对可执行目录与独立验证的 ZIP 字节；准确目标和预计旧版本都须匹配。只原子更新代码指针，**从不回退数据、撤回记录或预算**。另获允许后再启动并复核。只有第一版时没有可回滚的“上一版本”；可停止 ECS60，ECS45 保持原样。新版本尚未真实上线或迁移，因此不能保证任意未来版本都可回滚。

## 开发验证

仓库根执行 `python -B -X utf8 -m unittest -v tests.test_ecs_unified_service`。Linux 联测仅在普通用户、临时空目录内，使用固定内包、操作员提供的第二个**合成兼容构建**和合成本地证书；不向真实 systemd 安装/启停、不连云端。真实服务器安装和独立主机/移动网验收另行记录。
