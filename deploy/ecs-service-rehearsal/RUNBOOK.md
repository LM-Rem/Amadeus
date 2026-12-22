# ECS45：在 Ubuntu 上演练非 root 回环常驻服务

只用合成信息。此包并非正式部署：应用只在服务器自己的 127.0.0.1:18767 上用 HTTPS 提供 Mock 对话/语音。无 API、角色模型、域名、监听公网、代理或开机启动。不要添加安全组规则、隧道、端口转发或导入真实资料。本文命令针对 **已获准配置的专用演练 ECS**；不能在用户电脑/WSL 上按本节安装。

## 安装前

1. 从可信的独立交接取得外层 SHA-256，上传 ZIP 到服务器 /root；以下均在 root shell 分段执行。先停在任一失败处，不要继续。无需 apt 或购买服务。
2. 需要 systemd 系统实例、Python 3.11+、OpenSSL、空闲端口 18767，且此前未安装 ECS45。使用专用名称，所有安装目录必须不存在。不要覆盖已有实例。用下列命令检查；将 HEX 替换为独立交接中的 64 位散列：

```sh
set -eu
cd /root
printf '%s  %s\n' 'HEX' 'Amadeus-ECS-Service-Rehearsal.zip' | sha256sum --check
stage=$(mktemp -d /root/amadeus-ecs45-stage.XXXXXXXX)
python3 -I -B -m zipfile -e /root/Amadeus-ECS-Service-Rehearsal.zip "$stage"
cd "$stage"
ss -ltn 'sport = :18767'
systemd-analyze verify ./amadeus-ecs45.service
```

确认端口只有标题，没有 LISTEN 行。此时未安装。不要复用公开临时目录或从未校验的包运行脚本。

## 手动启动及重启

```sh
sh ./prepare.sh
systemctl cat amadeus-ecs45.service
systemctl start amadeus-ecs45.service
systemctl is-active amadeus-ecs45.service
ss -ltn 'sport = :18767'
pid=$(systemctl show -p MainPID --value amadeus-ecs45.service)
ps -o euid=,egid=,comm= -p "$pid"
curl --noproxy '*' --fail --silent --show-error --retry 8 --retry-connrefused --retry-delay 1 --cacert /etc/amadeus-ecs45/cert.pem https://127.0.0.1:18767/ -o /dev/null
python3 -I -B /opt/amadeus-ecs45/probe.py write
systemctl restart amadeus-ecs45.service
curl --noproxy '*' --fail --silent --show-error --retry 8 --retry-connrefused --retry-delay 1 --cacert /etc/amadeus-ecs45/cert.pem https://127.0.0.1:18767/ -o /dev/null
python3 -I -B /opt/amadeus-ecs45/probe.py read
```

预期：只有 127.0.0.1 监听，UID 非 0，两次 probe 都返回 ok；重启后只剩一条指定合成日程。脚本另外创建隔离口令和含回环 IP SAN 的七日临时证书，仅存在 ECS；不打印口令或私钥，不安装全局 CA。服务使用 systemd 的动态身份和凭据，除私有临时区仅其 StateDirectory 可写，限制 256 MiB、一个 CPU 配额、网络只许回环 IPv4。该主机若无法强制 IPAddress 限制须停止排查；不要以关闭限制或开放地址绕过。本包不接受启动端口或后端参数。默认 Restart=no，失败时明确停止等人检查。证书过期不续签、不降级 TLS。

## 离线备份、核对与回退

```sh
systemctl stop amadeus-ecs45.service
systemctl show -p ActiveState --value amadeus-ecs45.service
sh /opt/amadeus-ecs45/backup.sh
ss -ltn 'sport = :18767'
```

预期 inactive、输出 verified_offline_candidate、端口不再监听。脚本仅在已安装单元停下后，从专用 StateDirectory 复制主库和 .sync.sqlite3；若有未清理的 SQLite 临时文件则拒绝。备份副本和检查点分存 root 的独立目录。每次生成新的两个目录，不覆盖旧快照，失败留下的文件不能作为合格备份。检查点含散列、水位和合成身份，不含口令；调用方应独立保存**最后一次已知可信检查点**及备份位置。同机两个目录不构成异地容灾。若实例此后重新写入，旧检查点不能代表最新状态；再次停机从健康源产生可信检查点。不从待恢复副本反向生成检查点。

复核时，DB 和 ANCHOR 替换为已记录的备份文件与独立保存的**最新**可信检查点的绝对路径（不是该备份自行携带的历史检查点）：

```sh
python3 -I -B /opt/amadeus-ecs45/check_web_restore.py check --db "$DB" --checkpoint "$ANCHOR"
```

拒绝即维持离线，不改原库、不跳过删除记录。成功表示该离线副本可检查，**并不授权替换运行库或启动恢复服务**。修复/回灌需另行批准。本版未演练带真实数据回灌。停止就是无损功能回退；旧 #31 及其入口从未改动。若还须撤销单元注册，确认已停并核对链接目标后仅移除新建的专用链接：

```sh
test "$(systemctl show -p ActiveState --value amadeus-ecs45.service)" = inactive
test "$(readlink /etc/systemd/system/amadeus-ecs45.service)" = /opt/amadeus-ecs45/amadeus-ecs45.service
unlink /etc/systemd/system/amadeus-ecs45.service
systemctl daemon-reload
```

不自动清除任何数据库、凭据、代码或备份，不改变其他服务。部分安装失败时留在停止状态，检查 /opt/amadeus-ecs45、/etc/amadeus-ecs45 和专用链接；不要对通配目录执行递归删除，也不要覆盖已有状态重试。开机/跨机、异地备份、真实移动网、真实 API、音质与生产压测均是独立验收。
