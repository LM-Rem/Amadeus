# 2026-12-24 · 正式公网边缘独立付费文字与识音 #313

状态：已完成

## 任务与基线

- feat/plan-history cb2dc4a，接续 #306、#309 和 #311；仅补同一正式 Web+QQ 共用运行时的既有 IPv4 HTTPS 边缘精确白名单及独立合成验收。保留他人已有改动；不读真实用户资料、证书/密钥/角色/录音，不操作实际服务、SSH、模型、付费、公网或新增端口；未提交、未推送。

## 改动与决定

- 更新原候选 `deploy/https-edge/formal_ip_edge306.py`、`nginx-formal-ip306.conf.in`、[FORMAL-IP-EDGE306.md](../../deploy/https-edge/FORMAL-IP-EDGE306.md)，未改原线上模板或旧冻结。无需增加 #312 运行文件，已通知主控冻结前候选稳定。实际生产启用需另行签批新的内环资源与边缘范围，渲染参数绝非用户授权。
- `shared-pc` 的独立 `--allow-reviewed-paid-web` **默认关闭**；只增加 GET `/formal-web`、`/formal-web.js`、POST `/api/formal-web/open`、`close`、`paid/review`、`paid/send`。不暴露原 #286 独立页面的 text、speech 或 stop；真实 #311 与日常 Web/QQ 共用同一本机工位，保留新独立账本、工位可用性、同一 owner 会话、逐次核对及确认、期限、撤权、预算与不传历史；45秒上游等待，无自动重试。不自动付费，不为 QQ 授权。
- `--allow-reviewed-asr` **默认关闭且只允许 shared-pc**，仅 `POST /api/live/asr`，精确 `application/octet-stream`、单一 `X-Amadeus-ASR-Consent: recognize-current-pcm-draft-only`、同源 Origin、有效会话 cookie/CSRF 和后端正式 #309 独立签权。最大960000字节，与 `MAX_PCM_BYTES` 一致（16kHz 单声道 PCM16 30秒）；位置独立 960 KiB 内存正文缓冲、每IP同时2连接、45秒上游等待，不记正文或访问日志。奇数、超限、错误媒体类型/确认、重复确认头均拒。只根页 `/` 在上游实际给出确切 `camera=(), microphone=(self), geolocation=()` 时保留；未签、未开启及其他页一律禁止麦克风，摄像头与定位始终拒绝。识音仅同一已签 PC 工位出本轮可编辑草稿，不自动发送、不写记忆、不回退外部 API；工位撤权后不交付已排队 PCM。
- 两开关可任意独立组合，均需额外明确 owner 真实范围，角色开关及原 worker 开关不变，默认均关闭。真实 worker 仍走已审 SSH/内环；本轮测试公开边缘 worker 路径实际404，禁止 admin、私密、同步、见证、QQ、视觉/屏幕等其他路由。无新公网地址/域名/端口。保留 #306 原严格 TLS CA/IP、Host/Origin/转发头、Cookie/CSRF、请求行白名单、无重试、角色短租约及安全响应头。

## 验证与限制

- `python -B -X utf8 -m unittest -v tests.test_web_formal_ip_edge306 tests.test_web_formal_ip_edge313`：最终原生 Windows 10项（4通过、6仅Linux真实Nginx明确跳过，0.267秒）；WSL Ubuntu 26.04非root实际Nginx 10/10（19.001秒，包含 #306 全原测试）。复用 #51 已核本地 Ubuntu nginx 包、合成签名及TLS，只在自清理临时目录运行 own process；没有安装/联网或服务修改。初次Windows测试因 unittest 导入旧测试类重复收集3项，消除重复导入后以上为真实10项。git diff --check 无错误，仅原有CRLF警告。
- 新增 `tests/test_web_formal_ip_edge313.py`。#311 真实签名及独立账本、同一个共享 Web+QQ、真正 Nginx TLS：默认公开候选即使后台已挂载也404/禁麦；显式付费候选仅正确页面与两步报价，未登录、错CSRF/Origin 拒；报价前后未调用模拟提供商，逐次确认只送本轮，重放、工位上线、付费授权撤销拒，QQ 工位保持。商家运输仅 mock，不消耗任何实际额度。#309 真实共享 ASR 合成草稿：默认404，显式选项正确首页权限、错误头/未授权/跨源/超960000/奇数/重复确认拒；通过实有 worker 取得草稿、普通记录 head 不变；Web 撤权时已在队列的 PCM 不交付、QQ 仍独立工作。实际所有模型运算使用合成结果；两个子测试的 worker 均直接连接内环而非公开边缘。
- 未测生产公网、手机麦克风交互、真实付费请求/实际账单、音声模型/真实角色、长时资源压力；不可声称完成生产切换或实体体验。未再运行慢整仓，交主控统一验证和文档索引登记。

## 断点与下一步

- 独立代码与专项已稳定，向主控交付 #312 冻结。两新选项只供后续另行用户确切授权、真实内环签权及同一既有地址 TLS 验收时选用，各自保持独立默认关闭。先完成双端原源迁移/互证/证明新内环，再经用户另批原地址切流、手机实际登录与 ASR 草稿；如要真实云文报价，逐次明确确认与消费预算仍不可省。当前不执行以上实际操作。
