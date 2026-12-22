# 2026-12-22 · 取消本地次数门禁与软账本锁死（用户自控预算）

状态：已完成

## 任务与基线

- 执行方：Antigravity；分支：`feat/plan-history`；起始 HEAD：`1dc4fbc`；前序记录：[106](2026-12-22-106-ecs-daily85-ip-deploy.md)。
- 用户新决定（2026-12-22）：用户反馈百炼控制台无新调用记录（此前 `ls -la` 显示 `/etc/amadeus-daily79/dashscope.key` 为 117 字节，疑似粘贴异常），并明确要求去掉本地次数门禁，改由用户自行控制。
- 安全红线：保留回环 `127.0.0.1:18779`、登录鉴权、`__Host-amadeus_daily85_18779` Cookie、CSRF、单 IP 出口锁定与百炼北京固定域名；保留既有 `#85/#88` 代码槽和历史数据库文件不删；不读取/打印 `password`、`dashscope.key` 或 TLS 私钥；不主动调用付费模型接口；不提交/推送 Git。

## 改动与决定

- 新增 `amadeus/web_daily_live.py`：单人自控日常入口。
  - `_UnlimitedBudget(RequestBudget)`：内存无上限 no-op，不读写 `budget.sqlite3`；
  - `_LiveText(DashScopeTextBackend)`：北京 `qwen-flash`，每次调用复位单进程计数，仅向 stderr 输出脱敏异常类型；
  - `_LiveSpeech(DashScopeTTSBackend)`：北京 `qwen3-tts-flash / Maia`，每次调用复位单进程计数（`100` 为父类构造上限），不挂接 `cost-soft.sqlite3`，无 `disputed` 锁死，仅输出脱敏 HTTP 状态与错误码；
  - 在 `/current76` 页面与 `/current76.js` 中替换路由文案为真实百炼说明（自控预算，无本地次数门禁）。
- 新增 `tests/test_web_daily_live.py`：覆盖无上限预算单元校验，以及 Linux 非 root 下连续 6 轮文字 + 语音（突破原 `DAILY=2 / MONTHLY=5 / PROCESS=2`）与模拟上游失败后下一轮正常恢复。
- 更新 [ADR 0026](../adr/0026-备案前公网IP高位端口HTTPS接入.md)：补充用户取消本地次数门禁的决定说明。
- ECS（`120.25.145.99`）上线：在不修改原 `#85` verified slot 的前提下，将 `web_daily_live.py` 放入 `/opt/amadeus-daily79/live_override/web_daily_live.py` 并新增 `/opt/amadeus-daily79/live_entry.py`；仅更新 `/etc/systemd/system/amadeus-daily79.service.d/10-daily85.conf` 的 `ExecStart`，保留原有全部 `LoadCredential`、只读 resolver 与单 IP egress 限制。随时可将 `ExecStart` 改回 `/opt/amadeus-daily79/service88.py serve` 回退。

## 验证与限制

- Windows：`python -B -X utf8 -m unittest -v tests.test_web_daily_live tests.test_web_ip_edge tests.test_web_https_edge` → **Ran 10 tests in 0.212s — OK (skipped=4)**。
- WSL：`python3 -B -X utf8 -m unittest -v tests.test_web_daily_live` → **Ran 2 tests in 7.308s — OK**（真实非 root Linux 下完成 6 轮连续文字+语音及上游失败恢复）。
- ECS 与公网严格 TLS 验证（`d:\Desktop\Amadeus-ECS-CA.crt`，零登录/零付费调用）：`amadeus-daily79.service` 与 `amadeus-ip-edge.service` 均为 `active`；`127.0.0.1:18779` 与 `0.0.0.0:18443` 监听正常；`GET /` → `200`、`GET /api/session` → `401`、`GET /`（伪造 `Host: evil.test:18443`）→ `421`。
- 文档与格式检查：收尾复跑 `python tools/check_docs.py` 与 `git diff --check`。
- 未测项与边界：本轮未代用户重写 `dashscope.key` 或发起真实百炼付费调用；费用控制现完全依赖百炼控制台的月预算设置。

## 断点与下一步

- 线上已切换为无本地次数门禁版，无运行中临时任务。
- 用户下一步：在 Workbench 重新写入正确的纯 `sk-...` 百炼 Key（核对 `wc -c` 约 35 字节）并重启 `amadeus-daily79.service`，然后刷新 `https://120.25.145.99:18443/` 进 `/current76` 实测文字与日语语音；若仍失败，直接查看 `journalctl -u amadeus-daily79.service -n 20` 中的脱敏 `live_text_*`/`live_tts_error` 行。
