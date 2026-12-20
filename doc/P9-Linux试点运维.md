# P9 Linux 试点运维包

这是 #54 **仅合成、仅回环**的 TLS 候选的独立 Linux 运维层。它不安装 systemd 服务，不发布端口，不进入正常 Pocket/USB，也不接生产账号、证书或用户数据。它不能作为生产云主。

## 构建与解包

在 Amadeus 项目根，用既有 #54 已验 `build/p9-pilot/Amadeus-P9-Pilot.pyz`：

```text
python -B tools/build_p9_pilot_ops.py
```

生成 `build/p9-pilot-ops/Amadeus-P9-Pilot-Linux-Ops.zip`。ZIP 只包含原 zipapp、`pilotctl.py`、`README.md` 和三件载荷的摘要清单；不含证书、配置实值、数据库或凭据。不接受更名代用或覆盖已有 ZIP。清单仅用于工件一致性，不等于正式发布者签名。

Linux（或已有 Ubuntu WSL 2）用普通账号、Python 3.13+。建议把 ZIP 解到 Linux 自己的私有目录，运行状态不要放在 `/mnt/d`、Windows 共享或网络挂载。步骤中路径按本机替换：

```bash
umask 077
mkdir -p "$HOME/amadeus-pilot-ops"
python3 -m zipfile -e Amadeus-P9-Pilot-Linux-Ops.zip "$HOME/amadeus-pilot-ops"
cd "$HOME/amadeus-pilot-ops"
w="$HOME/amadeus-p9-synthetic-1"
python3 -I -B pilotctl.py --workspace "$w" init
```

`init` 仅接受明确指定的空工作区，会建立 `server/`、合成 `state/`、`backups/` 与 `inspection/`。此时没有任何监听。按[试点包](P9-试点包.md)放入你自己的短期**合成**材料：`server/pilot.json`、`server/server.pem`、`server/server.key`、`server/client-ca.pem`。证书目录由运行账号独占，私钥只准同账号读写（`0600`）。启动前已有 `init` 并不代表证书已配置，缺失材料必须拒启。

## 本机生命周期与备份

```bash
python3 -I -B pilotctl.py --workspace "$w" preflight
python3 -I -B pilotctl.py --workspace "$w" start
python3 -I -B pilotctl.py --workspace "$w" status
python3 -I -B pilotctl.py --workspace "$w" logs
python3 -I -B pilotctl.py --workspace "$w" stop

python3 -I -B pilotctl.py --workspace "$w" backup first
python3 -I -B pilotctl.py --workspace "$w" verify-backup first
python3 -I -B pilotctl.py --workspace "$w" rebuild first inspection-1
```

- `preflight` 校验固定工件、目录、证书配置和已有合成库，不监听。仅显式 `start` 创建回环 TLS，并以监督进程和本账号专用的本机管道来管理；`status` 返回真实，当配置端口设为 0 时使用就绪回报中的端口。正常 `stop` 只关闭同账号、同工作区控制端所拥有的进程，不按 PID 文件猜测或去停其它服务；Linux 内核会在监督进程意外退出时结束所属后台。
- `logs` 只读取最多 20 条固定生命周期事件，无请求、内容、设备身份或证书。监听阶段不能取备份；先停，再操作空的隔离输出位置。首名字母数字和短横线，不能传目录跳转。过期、混库、缺权威库或未知格式会拒绝；复建副本只供核验，不可用于主写或自动替换当前库。
- 如果要验证两个同机工作区，分别为它们执行 `init`；必须是不同状态和代次，快照不能跨工作区复建。文件系统内隔离不是实际跨主机或私域联网。

全套自动合成演练见 `research/clients/p9_pilot_wsl_ops_smoke.py --package <包路径>`，应在 Linux 原生临时目录运行并停止它创建的控制端。现有 Windows/实体 Pocket、生产 TLS 审计、真实资料及部署仍需独立验收。

