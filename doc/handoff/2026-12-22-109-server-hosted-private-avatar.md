# 2026-12-22 · 私用 ECS 登录后自动托管 Live2D 角色包

状态：已完成

## 任务与基线

- 执行方：Antigravity；分支：`feat/plan-history`；起始 HEAD：`1dc4fbc`；前序记录：[108](2026-12-22-108-neo-amadeus-live-ui.md)。
- 用户需求：个人私用场景下直接把 `.av86` 角色包（`3,755,156` 字节）放在 ECS，PC/手机登录后自动全屏呈现角色，无需每次手选本地文件。
- 安全边界：角色包未提交 Git，仅存放在 ECS 受限私有目录 `/var/lib/amadeus-daily79/private_avatar/role.av86`（`amadeus-d79:amadeus-d79 0700/0600`）；`GET /api/live-avatar-pack` 强制登录鉴权（未登录严格 `401`）；前端仍走不透明沙盒 `iframe` 完成 33 件 SHA-256 校验后全屏渲染；删除该文件即退回本地手选模式。

## 改动与决定

- `amadeus/web_daily_live.py`：新增需登录的 `GET /api/live-avatar-pack`（读取 `state/private_avatar/role.av86`，限定常规文件且 `<= 12 MiB`，缺失返回 `404`）。
- `deploy/https-edge/ip_edge.py`：`GET` 白名单加入 `/api/live-avatar-pack`。
- `clients/live_ui/stage.js` & `clients/live_ui/live.js`：登录进入主舞台后自动请求 `/api/live-avatar-pack`，以 `ArrayBuffer` 零拷贝 `postMessage` 送入不透明沙盒自动核验并全屏渲染；若服务器无包或请求失败，自动回退至中心手动选择本地文件入口。
- `tests/test_web_daily_live.py` & `tests/test_web_ip_edge.py`：补充 `/api/live-avatar-pack` 未登录 `401`、缺失 `404`、存在时 `200` 返回精确字节与 Nginx 白名单测试。
- 更新 [ADR 0026](../adr/0026-备案前公网IP高位端口HTTPS接入.md)：补充私用 ECS 登录后自动托管角色包决定。
- ECS（`120.25.145.99`）部署：直传 `assets/live2d/私人角色.av86` 至 `/var/lib/amadeus-daily79/private_avatar/role.av86`（`amadeus-d79:amadeus-d79 0600`），同步更新 `web_daily_live.py`、`live.js`、`stage.js` 与 `nginx.conf`，`nginx -t` 通过并重启双服务。

## 验证与限制

- JS 语法检查：`node --check clients/live_ui/live.js`、`node --check clients/live_ui/stage.js` 通过。
- Windows：`python -B -X utf8 -m unittest -v tests.test_web_daily_live tests.test_web_ip_edge tests.test_web_https_edge` → **Ran 11 tests in 0.191s — OK (skipped=4)**。
- WSL：`python3 -B -X utf8 -m unittest -v tests.test_web_daily_live tests.test_web_ip_edge tests.test_web_https_edge` → **Ran 11 tests in 8.039s — OK (skipped=3)**（含 `/api/live-avatar-pack` 401/404/200 实测）。
- ECS 公网严格 TLS 验证：收尾命令复测 `GET /` → `200`、`GET /api/live-avatar-pack` → `401`、`GET /live-stage-frame` → `401`。
- 未测项与边界：本轮未代用户登录浏览器截屏验视实际 WebGL 渲染帧；若后续需要更换角色包，只需覆盖 `/var/lib/amadeus-daily79/private_avatar/role.av86` 并保持权限 `0600 amadeus-d79:amadeus-d79`（无需重启服务）。

## 断点与下一步

- 已全部部署上线。用户刷新 `https://120.25.145.99:18443/`（`Ctrl+Shift+R`）登录后，PC 和手机都会自动全屏加载红莉栖，无需再手选文件。
