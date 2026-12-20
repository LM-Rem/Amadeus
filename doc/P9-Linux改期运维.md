# P9 Linux 手机改期运维

这是 [改期服务工件](P9-改期服务工件.md) 的单独 Linux 运维版，使用固定的 #64 编辑后端。它只支持回环、短期合成证书和固定样例。不安装系统服务，不面向生产，不启用日常 Pocket、USB 或网络地址。

## 运行

在项目根用现有 Python 构建：

```powershell
.\.venv\Scripts\python.exe -B -m tools.build_p9_editor_ops
```

产物 `build/p9-editor-ops/Amadeus-P9-Editor-Linux-Ops.zip`，不含身份私钥、配置实值、数据库或 APK。不覆盖已有工件。将包解到 Linux 原生私有目录，普通账号运行（不要把运行状态放在 `/mnt/d`、Windows 共享或网络挂载）：

```bash
umask 077
w="$HOME/amadeus-p9-synthetic-editor"
python3 -I -B pilotctl.py --workspace "$w" init
```

在新工作区的 `server/` 按 [改期服务配置](P9-改期服务工件.md) 放入短期合成 `pilot.json`、`server.pem`、`server.key`、`client-ca.pem`，再放第三个独立改期身份的**公证书** `editor.pem`。服务侧不需要移动或桌面客户端的私钥。缺文件或旧只读身份重复用作编辑时不启动。预检不建立网络连接：

```bash
python3 -I -B pilotctl.py --workspace "$w" preflight
python3 -I -B pilotctl.py --workspace "$w" start
python3 -I -B pilotctl.py --workspace "$w" status
python3 -I -B pilotctl.py --workspace "$w" stop
python3 -I -B pilotctl.py --workspace "$w" backup first
python3 -I -B pilotctl.py --workspace "$w" verify-backup first
python3 -I -B pilotctl.py --workspace "$w" rebuild first inspection-1
```

## 隔离回退

先停止编辑试点，保留原编辑工件和账本。若要使用 [#56 原移动只读试点](P9-Linux试点运维.md)，在**另一个原生工作目录**按其说明配置与启动。两包互相拒绝操作对方目录；不会把编辑数据转换给只读服务，也不会用备份替换当前库。重建仅供核验；撤回前旧备份、异库快照或缺有效权威库时禁止复建。不要越过这条边界恢复生产档案。

实体手机、实际跨机、正式账号及证书管理、真实资料、云生产均未包含。
