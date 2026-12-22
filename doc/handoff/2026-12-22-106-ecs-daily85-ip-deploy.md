# 2026-12-22 · ECS #85/#88 百炼栈与 18443 Nginx IP HTTPS 部署

状态：已完成

## 任务与基线

- 执行方：Antigravity；分支：`feat/plan-history`；起始 HEAD：`1dc4fbc`；前序记录：[105](2026-12-22-105-ip-edge-ecs-deployment-prep.md)。
- 用户授权：明确同意通过本机 SSH 操作 `root@120.25.145.99` 执行 `#85/#88` 后端（北京百炼 `llm-l4xlr84b4s1t89zp`，`soft-text-tts`，5 元/月软预算，`qwen-flash` + `qwen3-tts-flash`）与 `18443/TCP` Nginx IP HTTPS 反代部署；已提前放行安全组 `TCP 18443`，百炼预算已调至 5 元，用户已自行通过 Workbench 隐藏输入写入 `/etc/amadeus-daily79/password` 与 `/etc/amadeus-daily79/dashscope.key`。
- 期初账目（用户提供）：`qwen-flash` 1 次（¥0.000）、`qwen3-tts-flash` 3 次（¥0.003，即 `3000000` nano 元）。
- 安全红线：全程未读取、打印或传输 `password`、`dashscope.key` 或 TLS 私钥；未主动触发付费模型请求；未提交/推送 Git。

## 改动与决定

- ECS（`120.25.145.99`）：
  - 校验并上传 `Amadeus-Daily85-Offline.zip`（SHA-256 `bbc07503d64836d60db04c02d8820ef4e70761a12568493e03c7efc0b6574acc`），解压校验内部运行包 `Amadeus-Daily85-Runtime.zip`（SHA-256 `db72bdbf85ca9a8c1db5b4453fae8f1b1b95ddc554d0023f1b7e3a7d39a6d4c6`）。
  - 并排安装 `ops88.py`、`service88.py`、`cost_floor88.py`、`ledger85.py` 与 `tools/daily_bundle85.py` 至 `/opt/amadeus-daily79/`；切换 active slot 并完成升级停机备份（ID `b7cb44229932d33cbdc579526cf4157f`）。
  - 写入 `/etc/amadeus-daily79/provider-policy.json`（`mode: "soft-text-tts"`, `workspace: "llm-l4xlr84b4s1t89zp"`, `approvedIPv4: "47.94.20.201"`, `capFen: 500`, `validUntil: "2027-01-21"`）。
  - 通过 `ledger85.py render < /etc/amadeus-daily79-anchors/latest.json`（说明：SSH 管道 stdin 在 `os.dup2` 后不可 seek，改用常规文件重定向即可通过，无需改代码）生成并安装只读 `/etc/amadeus-daily79/hosts85`、`nsswitch85.conf` 与 systemd drop-in `10-daily85.conf`、`20-egress85.conf`。
  - 续签内部回环自签证书 `/etc/amadeus-daily79/cert.pem` + `key.pem` 为 365 天（`SAN=IP:127.0.0.1`）。
  - 初始化 5 元软账本（`--opening-nano 3000000 --previous-text 1 --previous-tts 3`）并完成建库后停机备份（ID `f7fb6e422bc506964ac5ec0a63b3563b`），启动 `amadeus-daily79.service`。
  - 安装 `nginx/1.28.3 (Ubuntu)` 并禁用默认 80 站点；在 `/opt/amadeus-ip-edge` 签发私用根 CA（365 天）及 `SAN=IP:120.25.145.99` 叶证书（90 天），启用独立单元 `amadeus-ip-edge.service`（`0.0.0.0:18443` → `https://127.0.0.1:18779`），清理 `/root/amadeus-stage`。
- 本地：`C:\Users\iRem\.ssh\id_ed25519`（仅本机保留）；CA 公钥（不含私钥）拉回 `d:\Desktop\Amadeus-ECS-CA.crt` 供用户导入信任。仓库业务代码未改。

## 验证与限制

- ECS 服务状态：`amadeus-daily79.service` `active`，仅监听 `127.0.0.1:18779`；`amadeus-ip-edge.service` `active`，`nginx -t` 通过，监听 `0.0.0.0:18443`。
- 本机公网 HTTPS 严格 TLS 验证（使用 `d:\Desktop\Amadeus-ECS-CA.crt`）：
  - `GET https://120.25.145.99:18443/` → `200`（`text/html; charset=utf-8`）
  - `GET https://120.25.145.99:18443/api/session` → `401`（未登录拦截）
  - `GET https://120.25.145.99:18443/` 带 `Host: evil.test:18443` → `421`（精确 Host 拦截）
- 文档与格式检查：收尾时复跑 `python tools/check_docs.py` 与 `git diff --check`。
- 未测项与边界：本轮未代用户执行登录、日程写入或真实百炼文字/语音付费调用（留由用户导入 CA 证书后首验）；`capFen: 500` 为软预算非硬封顶；`validUntil` 为 `2027-01-21`、`edge.crt` 为 90 天，到期前需续期；ICP 备案完成后应切换至正式域名 443（`edge.py`）。

## 断点与下一步

- 部署已完成，线上服务正常运行（无后台临时任务）。
- 用户下一步：将 `d:\Desktop\Amadeus-ECS-CA.crt` 导入本机 Windows/手机信任根证书 → 浏览器打开 `https://120.25.145.99:18443/` 登录 → 写测试日程 → 进 `/current76` 实测一句 `qwen-flash` 文字与单段 `qwen3-tts-flash / Maia` 日语朗读并核对百炼账单。
