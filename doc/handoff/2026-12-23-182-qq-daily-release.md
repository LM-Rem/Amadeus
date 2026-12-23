# 2026-12-23 · #181 日用 QQ 正式更新 #182

状态：已完成

## 任务与基线

- Dot，feat/plan-history b8738aa；接续 [#176](2026-12-23-176-qq-daily-main.md)，用户明确同意整仓回归通过后正式升级 #181、冷备、短停、开启模型自动媒体（仅 PC 本地语音与本次合成笑脸），常驻主动消息/付费仍关。保留原云端与 PC AMF1 配对、真实状态，不迁移 AMF2。

## 改动与决定

- 已在 ECS `/opt/amadeus-qq181` 独立 slot 核对归档 SHA 与150 payload逐文件摘要，root 所有只读代码；从 #149 配对启动器准备 `launch181-paired-qq.py`，复用 `/opt/amadeus-qq171/deps`、QQ 固定地址只读映射、原状态和凭据目录，仅预备 `60-qq181.conf.staged` ExecStart 覆盖，没有安装正式覆盖或更改现有配置；不在整仓回归通过前实施正式切换。升级后本人重启新版 Bridge，再验证非 /voice 的自动语音及已授权笑脸 ID。

- 19:26 左右整仓成功后实施正式事务：两服务短停，root-only冷备 `/var/backups/amadeus-qq181.fe8czu55`，日用 7 文件/4 SQLite、QQ 3 文件/3 SQLite，逐散列/完整性核验；独立保存过去授权 JSON（非密钥）用于代码回退，不复制真实凭据。不还原旧数据库。使用 QQ #175 合成笑脸的临时普通 PNG 副本经新工具加入本人实际白名单 ID `smile`；未使用版权素材，用户授权临时图。只 `auto-media-on`；原 voice=true、proactive/AI/memory/cloud=false、cloudQuota null，原 owner/app 及其他配置值一致。
- 安装 `60-qq181.conf` 仅 ExecStart 指向新槽，保持 #170 的固定 QQ 出站、原 provider hosts/NSS、两回环监听、原 SSH 与证书，无新增公网入口。不更改 #170 源包；若回退，仅撤本轮 drop-in 并恢复旧授权 JSON，保留后续数据库事件，不重建配对。用户需重启新版 Bridge 源码入口才支持自动媒体。

## 验证与限制

- #181 双平台空目录通过、WSL QQ 专项 135 项含3环境跳过；整仓 Windows 回归 1524 项，1462 pass、62环境跳过、0失败（661.598s）。ECS 非 root `-I -S` 新旧QQ模块、原生 pysilk、websocket 导入成功，预备阶段原两服务 active、新覆盖未安装；正式阶段 #181 网关健康 ready/0s，原首页/CSS/JS 200、匿名 session 401、QQ公网路由404、原18779/19855回环监听保持；原 inbox done6。现 autoMedia=true、voice=true、cloud=false、常驻主动关；升级时尚未实测模型自选媒体；本人随后执行上述实机测试。19:31 本人确认成功，ECS 脱敏状态再次核验两服务 active、网关 ready、lastMedia=image_sent、inbox done 由6增至7。真实自动媒体已验收；未由维护者主动发消息或调用模型。

## 断点与下一步

- 正式升级和自然语句触发本机语音/图片实机验收已完成。后续常驻主动跟进、选定个人表情素材和付费云能力均待独立授权；当前常驻主动和付费仍关。
