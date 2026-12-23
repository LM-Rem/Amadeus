# 2026-12-23 · ECS 正式切换 #149

状态：已完成

## 任务与基线

- Dot，feat/plan-history，HEAD 9e25e5d，接续 [#150](2026-12-23-150-ecs-ssh-pilot.md)。已有工作区改动保留。
- 14:55 用户明确授权短停、ECS 本地一致冷备及 #149 正式切换；保持原数据、口令、预算、旧代码，不新开公网端口，不调用付费 API。

## 改动与决定

- 在 `/opt/amadeus-daily79/product149-1aa4dd21f2be6695` 严格验包解出 125 个文件（SHA-256 `1aa4dd21f2be66954c2ff55e8fc4c50633e7d16590c49d056861d52aac7e1344`）；root-owned 0755 目录和 0644 文件，`launch149.py` 仅加入此槽，检查导入源，再调用 `web_daily_live.main`。原 #85/114 的冻结包、覆盖层与 active.json 完全保留。
- 仅新增 `/etc/systemd/system/amadeus-daily79.service.d/30-product149.conf` 覆盖 ExecStart；原非 root 用户、StateDirectory、凭据、最小权限、IP 出口限制、资源上限和绑定端口保留。`Restart=no` 原有策略未改；网关原 enabled。网关以冻结候选渲染，差异仅两个脚本 GET、反思/跟进/清视觉 POST、视觉 lane 安全头与 img-src blob:；原 IP HTTPS、Host/Origin/认证/上游 TLS/限流和私有路由屏障保持。`nginx -t` 通过，原证书不变。
- 停网关与后端完成两次冷备：首次 `/var/backups/amadeus-product149.eQauQAxn`；第二次并最终成功切换前 `/var/backups/amadeus-product149.KLdAhcE3`。均为 ECS root:root 0700，原状态全目录本机保留元数据/逐文件散列一致，7 文件、4 SQLite integrity_check、AMF1 与账本 application_id 检查通过，JSON 结构校验。备份含原业务状态，**不外传、不得用旧备份做普通代码回退**。备份目录另保留旧网关、服务/覆盖配置及 active.json；真实密钥文件原处未改、未复制出服务器。
- 首次新后端成功、网关启动后本机系统 CA 校验未能建立现有证书链；预设事务自动停止新版、恢复原 nginx 配置并撤下新 drop-in、重启 #114；两个服务 active，外部默认信任 HTTPS 200，证明实际回退成功。原因确认：ECS Python 默认根证书 unable to get local issuer，现有 edge.crt 显式可信锚及 IP 校验正常；Windows Python 默认信任链通过。没有改证书信任或使用忽略验证。二次重新停机冷备，内部用原网关证书固定校验，外部另用 Windows Python 默认信任和主机名验证，成功。

## 验证与限制

- #150 实际 #114 纯代码副本与 #149 的合成升退已通过；本轮实际系统服务切换/自动代码回退/再次切换均成功。最终 systemd `amadeus-daily79.service` PID 81199、`amadeus-ip-edge.service` PID 81210 均 active；后端约 21.4 MB，原 256 MiB 限制不变。原端口集合不变，公网 18443 与 SSH，内部 18779。
- 最终外部 TLS GET /、/live.css、/live.js、/visual128.js、/reflection127.js 均 200，逐字节等于冻结 #149 对应文件；匿名 session/status/avatar、反思/主动跟进/清视觉均 401；私有副本和 PC 本地 API 404；内部 TLS 验证拒恶意 Host (421) 与跨源登录 (403)。未登录、无付费调用。
- 上线后与第二次冷备散列比较：cloud.db、cloud.db.sync.sqlite3、budget.sqlite3、cost-soft.sqlite3、live_settings.json、live_sessions.json 六文件全部相同。用户原密码、角色包未改，未迁移 AMF2。该证明是启动时保持数据，不等于实体手机登录、语音与真实同步已验证。

## 断点与下一步

- 2026-12-23 15:00 左右，#149 实际对既有 HTTPS 入口上线。请用户电脑强制刷新及手机登录确认原记录，再使用合成日程验证同端/双端、移动网络及后续独立电脑与语音。用户明确本轮不付费；真实 API 发问/语音后续单独确认。
- 代码回退：经授权停网关/后端；移除仅本轮 `30-product149.conf`，恢复最终冷备目录的 nginx.conf，daemon-reload，nginx -t，先启动原 backend 再启动 edge，验证 TLS 与数据。禁止直接还原冷备覆盖新增记录。旧备份长期保留/轮转、systemd 故障自启、备案域名、AMF2 数据迁移和跨机水位仍另验。
