# 备案前公网 IP + 高位端口 HTTPS 部署操作手册（#85/#88 + 百炼 5 元/月软预算）

本手册指导你在 **ICP 备案通过前**，在已有 Ubuntu 26.04 ECS 上通过 `https://<公网IPv4>:18443/` 安全启用阿里云百炼 `#85/#88` 单人日用服务（`qwen-flash` + `qwen3-tts-flash`，5 元/月软预算）。决策与安全边界见 [ADR 0026](../../doc/adr/0026-备案前公网IP高位端口HTTPS接入.md)。

> [!CAUTION]
> - 绝不要把 API Key、登录口令、证书私钥或个人历史对话粘贴到聊天、Git 仓库或公开日志中。
> - `capFen: 500`（5 元/月）是**软预算**，百炼统计与停用有延迟，不保证绝对零超额；请在百炼控制台同步开启月预算与告警。
> - 后端 Python 服务始终只监听 `127.0.0.1:18779`，不要改动它直接暴露到公网。

## 一、在阿里云控制台准备（约 5 分钟）

1. **记录 ECS 公网 IPv4**（下称 `<PUBLIC_IP>`），并确认本机已安装 `nginx` 和 `openssl`（`sudo apt update && sudo apt install -y nginx openssl`；不要覆盖你已有其他站点的 Nginx 主配置）。
2. **安全组放行高位端口**：在 ECS 对应安全组新增一条入站规则：
   - 协议端口：`TCP 18443/18443`
   - 授权对象：优先填你常用家庭宽带/代理出口 IP；若需手机移动网随时访问，填 `0.0.0.0/0`（必须保持 HTTPS + 强口令 + Nginx 限速，不要放行 `18779`、`80` 或 `443`）。
3. **百炼控制台确认**：
   - 使用北京地域（`cn-beijing`）专用业务空间，记下工作空间短名 `<WORKSPACE>`（形如 `ws-xxxx`）。
   - 确认专用 API Key 有效期 ≤ 31 天，并确认月预算设置与提醒已启用。
   - 记录期初状态：截至部署时刻本月已产生费用（折算为 nano 元，1 元 = `1000000000` nano）、本月已用文字次数和语音次数（全新 Key 且本月未调用过时均为 `0`；若已有调用请按实际账单填写，切勿填假零）。
   - 在 ECS 上解析一次百炼北京工作空间域名对应的真实 IPv4（如 `getent ahostsv4 <WORKSPACE>.cn-beijing.maas.aliyuncs.com`），选定核验后的单个 `<PROVIDER_IP>`。

## 二、准备外层 IP 证书与内部上游证书

需要两套**独立**证书（不复用系统其他站点证书）：

1. **外层边缘证书**（`/opt/amadeus-ip-edge/edge.crt` 与 `edge.key`，SAN 必须包含 `IP:<PUBLIC_IP>`）：
   - 推荐：使用你的公网 IP 证书（若有），确保客户端浏览器信任。
   - 过渡备选：在 ECS 上用自建私用 CA 签发包含 `subjectAltName=IP:<PUBLIC_IP>` 的叶证书，并仅将 CA 根证书导入你自己的手机/电脑。**不要**在浏览器点“忽略证书警告”。
2. **内部上游证书**（`/etc/amadeus-daily79/cert.pem` 与 `key.pem`，及其 CA `/opt/amadeus-ip-edge/upstream-ca.pem`）：
   - 须包含 `subjectAltName=IP:127.0.0.1`（供 Nginx 校验 `proxy_ssl_name 127.0.0.1`）。
   - 已有 `#79` 回环测试证书可直接核对 SAN 是否含 `IP:127.0.0.1`，并复制其 CA 公钥（若自签则复制其证书）到 `/opt/amadeus-ip-edge/upstream-ca.pem`。

## 三、上传并初始化 `#85/#88` 后端（仅监听 `127.0.0.1:18779`）

1. 在本地核对离线包 SHA-256 后上传至 ECS：
   - 文件：`build/daily-service85/bbc07503d64836d6/Amadeus-Daily85-Offline.zip`
   - 完整步骤与安全校验见 [RUNBOOK-85.md](../daily-service85/RUNBOOK-85.md) 与 [RUNBOOK-88.md](../daily-service85/RUNBOOK-88.md)。
2. 若 ECS 上还没有初始化过 `amadeus-d79` 用户、`/opt/amadeus-daily79` 和 `/var/lib/amadeus-daily79`，先按 `RUNBOOK-85.md` 完成专用用户、目录与初始空库初始化（已存在 `#79` 演练环境则按 `RUNBOOK-85.md` 做 `ops88.py backup` 升级独立锚点，**不要**重跑 `init`）。
3. 由 `root` 在 `/etc/amadeus-daily79/` 创建以下受限文件（目录 `0700`，敏感文件 `0600` 或 `0400`）：
   - `password`：你的强登录口令（独立随机字符串，勿与系统密码或 API Key 复用）。
   - `dashscope.key`：百炼专用 API Key。
   - `provider-policy.json`（替换 `<WORKSPACE>`、`<PROVIDER_IP>` 和过期日期 `<YYYY-MM-DD>`，不超过 31 天）：

```json
{
  "version": 2,
  "mode": "soft-text-tts",
  "workspace": "<WORKSPACE>",
  "approvedIPv4": "<PROVIDER_IP>",
  "capFen": 500,
  "credentialScope": "dedicated-credential-fixed-service-only",
  "risk": "provider-stop-delayed-not-a-bill-cap",
  "content": "current-input-and-separately-reviewed-japanese-segment-maia",
  "validUntil": "<YYYY-MM-DD>",
  "ownerApproved": true,
  "openingCostsReconciled": true,
  "exclusiveEgress": true
}
```

4. 仍在停机状态下，依次执行（具体参数以 `RUNBOOK-85.md` 与 `RUNBOOK-88.md` 为准）：
   - `sudo /usr/bin/python3 -I -S -B ledger85.py render`：人工审核输出的只读 resolver 与 systemd cgroup-BPF IPv4 egress drop-in，按提示安装（确保仅允许访问 `127.0.0.1` 和 `<PROVIDER_IP>`）。
   - `sudo /usr/bin/python3 -I -S -B ledger85.py init-ledger --opening-nano <期初nano元> --previous-text <期初文字次数> --previous-tts <期初语音次数>`（全新未使用 Key 均为 `0`）。
   - 使用 `ops88.py backup` 再做一次**建库后的独立停机备份**。
5. 配置 `amadeus-daily79.service` 的 `LoadCredential` 挂载 `password`、`cert.pem`、`key.pem`、`provider-policy.json`、`dashscope.key`，启动服务并确认仅监听 `127.0.0.1:18779`：

```bash
sudo systemctl start amadeus-daily79.service
sudo ss -tlnp | grep 18779
```

## 四、生成并启动独立 Nginx IP HTTPS 边缘（`18443/TCP`）

1. 在本地仓库根生成 Nginx 配置并上传到 ECS 的 `/opt/amadeus-ip-edge/nginx.conf`：

```bash
python -B -X utf8 deploy/https-edge/ip_edge.py render-ip --public-ip <PUBLIC_IP> --port 18443 --upstream-port 18779 > nginx-ip.conf
```

2. 在 ECS 准备专用目录与临时目录（**不要**放进 `/etc/nginx/sites-enabled` 覆盖现有站点）：

```bash
sudo mkdir -p /opt/amadeus-ip-edge/{client-temp,proxy-temp,fastcgi-temp,uwsgi-temp,scgi-temp}
sudo cp nginx-ip.conf /opt/amadeus-ip-edge/nginx.conf
sudo chmod 600 /opt/amadeus-ip-edge/edge.key
sudo chmod 644 /opt/amadeus-ip-edge/edge.crt /opt/amadeus-ip-edge/upstream-ca.pem /opt/amadeus-ip-edge/nginx.conf
```

3. 校验配置并启动独立 Nginx 进程：

```bash
sudo nginx -t -p /opt/amadeus-ip-edge -c nginx.conf
sudo nginx -p /opt/amadeus-ip-edge -c nginx.conf
sudo ss -tlnp | grep 18443
```

## 五、首验清单与回滚

1. **未登录拦截**：浏览器访问 `https://<PUBLIC_IP>:18443/api/session` 应返回 `401`。
2. **登录与日程**：打开 `https://<PUBLIC_IP>:18443/`，使用 `password` 登录，新建一条测试日程并刷新确认持久化。
3. **当前回答页真实文字与语音首验**：进入 `/current76`（或“当前回答 · 逐段确认朗读”），输入一句短测试文本并勾选确认发送（预期调用 `qwen-flash`）；拿到回复后先看日语原文，勾选单段确认后试听（预期调用 `qwen3-tts-flash / Maia`），同时核对百炼控制台账单与本地费用账本。
4. **退出验证**：点击退出后访问 `/api/session` 应再次返回 `401`。
5. **一键回滚（仅收回公网入口）**：

```bash
sudo nginx -p /opt/amadeus-ip-edge -c nginx.conf -s stop
```

   随后在阿里云安全组删除 `TCP 18443` 入站规则。业务库与费用账本保持完好。

6. **备案通过后的迁移**：域名 ICP 备案获批后，按 [README.md](README.md) 使用 `deploy/https-edge/edge.py` 切换到正式域名 `443/TCP` 入口，再停掉 IP 边缘并关闭 `18443` 端口。

## 六、自控日常模式与全屏 Live2D 前端（线上当前形态）

按 [ADR 0026](../../doc/adr/0026-备案前公网IP高位端口HTTPS接入.md) 的两项补充决定，线上当前运行形态如下（保留原 `#85/#88` 代码槽与历史数据库不删）：

- **自控预算入口（取消本地次数门禁）**：`/opt/amadeus-daily79/live_entry.py` 加载 `/opt/amadeus-daily79/live_override/web_daily_live.py`（对应仓库 [web_daily_live.py](../../amadeus/web_daily_live.py)），在 `10-daily85.conf` 中替换 `ExecStart` 即可启用；保留回环 `127.0.0.1:18779`、登录鉴权、`__Host-` Cookie、CSRF 与单 IP 出口限制，取消 `budget.sqlite3` 本地次数门禁与软账本 `disputed` 锁死，费用完全由百炼控制台预算管理。随时将 `ExecStart` 改回 `/opt/amadeus-daily79/service88.py serve` 并重启即可回退。
- **全新全屏 Live2D 前端（`clients/live_ui/`）**：部署在 `/opt/amadeus-daily79/live_override/live_ui/`，经 `ip_edge.py` 渲染的 Nginx 配置放行 `/`、`/live.css`、`/live.js` 与需登录的 `/live-stage-frame`（专用 `location = /live-stage-frame` 透传沙盒 `sha256` CSP 与 `SAMEORIGIN`）。原 `/current76` 保留作旧版诊断入口。
- **私用角色包自动托管**：私有 `.av86` 角色包（绝不提交 Git）放在 `/var/lib/amadeus-daily79/private_avatar/role.av86`（属主 `amadeus-d79:amadeus-d79`，目录 `0700`、文件 `0600`），仅经需登录鉴权的 `GET /api/live-avatar-pack` 提供（未登录 `401`）。更换角色只需覆盖该文件并保持权限（无需重启服务）；删除该文件即退回前端手动选择本地文件模式。

## 七、多轮记忆、私密模式与双栈升级清单（本地就绪，待授权热更）

当准备将 `#110` 升级同步至 ECS 时（**不改变 `AMF1` 数据库结构，无需迁移旧库**）：

1. **可选 `provider-policy.json` 字段**（全部有安全默认值，兼容旧配置）：
   - `"stack"`：`"legacy-2026"`（默认，`qwen-flash` + `qwen3-tts-flash / Maia`）或 `"successor-2027"`（`qwen3.8-flash` + `qwen-audio-3.1-tts-flash / longanhuan_v3.1`，用于 2027-03-01 前切换）。
   - `"contextMode"`：`"memory"`（默认，启用有界多轮历史与有效日程注入）或 `"stateless"`（退回无记忆单轮）。
   - `"persona"`：默认 `"kurisu-v5"`，仅接受 `amadeus/persona.py` 白名单角色卡。
2. **新增白名单路由（经 `ip_edge.py` 渲染）**：
   - `GET /api/live/status`：返回当前模型栈、语音模型/音色、记忆策略、人格版本、托管角色包可用性及有效日程/历史轮数。
   - `POST /api/live/memory/query`：只读检索有效日程（含原定/现定日期对比）与未撤回普通对话依据。
   - `POST /api/live/private/{new,show,speak,stop}`：纯内存私密回合，不读写 SQLite，退出/撤销立即清空。
3. **热更步骤（仅在获得明确部署授权后执行）**：
   - 同步 `amadeus/web_live_context.py`、`amadeus/web_daily_live.py`、`amadeus/persona.py`、`amadeus/cards/`（若远端缺失）及 `clients/live_ui/*` 至 `/opt/amadeus-daily79/live_override/`。
   - 用 `python -B -X utf8 deploy/https-edge/ip_edge.py render-ip --public-ip <PUBLIC_IP> --port 18443 --upstream-port 18779` 重新生成 `/opt/amadeus-ip-edge/nginx.conf`，跑 `nginx -t` 后重启双服务。
   - 如切换 `successor-2027`，建议先在百炼控制台确认 `qwen3.8-flash` 与 `qwen-audio-3.1-tts-flash` 已开通并实测单次计费后再改 `provider-policy.json`。

## 八、星空 UI、语音识别、自定义多厂商模型与电脑端本地桥接（本地就绪，待授权热更）

当准备将 `#111` 同步至 ECS 时：

1. **新增文件**：`amadeus/web_live_providers.py`、`amadeus/web_pc_bridge.py`（及更新 `web_daily_live.py` 与 `clients/live_ui/*`）。
2. **新增路由（已由 `ip_edge.py` / `nginx-ip.conf.in` 放行）**：
   - `GET/POST /api/live/settings`：多厂商预设与只写 API Key 服务端存储（`STATE_DIRECTORY/live_settings.json`，权限 `0600`，绝不回传明文密钥）。
   - `POST /api/live/asr`（独立 `client_max_body_size 2m`）：16 kHz 单声道 PCM 识别入口，支持电脑端 SenseVoice 及百炼/硅基流动/OpenAI/Groq 等云端 ASR。
   - `POST /api/live/pc-bridge/exchange`（独立 `client_max_body_size 4m`，仅放行 `Authorization: Bearer <pc-bridge.token>`）：供电脑端 `Amadeus-PC-Bridge.cmd` 出站轮询接入本地 Ollama / Supertonic / LocalKurisu / SenseVoice。
   - `GET /api/live-avatar-pack` 新增 `ETag` 与 `If-None-Match` → `304 Not Modified`，配合浏览器 IndexedDB 缓存实现角色秒开。
3. **可选 `pc-bridge.token`**：如需启用电脑端本地模型桥接，在 `/etc/amadeus-daily79/pc-bridge.token`（`0600`）写入 ≥24 位随机令牌并加入 `LoadCredential`；未配置时该端点返回 `404`（fail-closed）。
4. **外联出口提示**：若在 ECS 启用非北京百炼的自定义外部厂商 API（如 DeepSeek、OpenAI、硅基流动、Groq），需人工审核调整 `20-egress85.conf` 出口限制后再调用；只用电脑本地桥接或默认百炼时无需放宽出口。
