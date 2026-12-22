# 2026-12-22 · 独立 ECS 运维与 API 接入准备

状态：已完成

## 任务与基线

- Dot，feat/plan-history@ba7fe80；保留前序未提交改动。承接[独立 ECS 回环](2026-12-22-41-ecs-loopback.md)。用户已明确授权使用已登录的 Workbench，仅该 ECS 的隔离部署准备；不开放公网、无新增付费、不读取账号密钥。
- 四路免费原生 GPT-6.2 Astra Ultra 分工：#43 文本 API、#44 TTS API、#45 受限运维候选、#46 私人跨网接入方案。合成或本地测试优先，尚不使用实际服务商凭据。

## 改动与决定

- 已通过用户本机 Edge 的现有 Workbench 复核 ECS 远端终端，确认 Python 3.14.4、OpenSSL 3.5.5、systemd 259、可用内存 1178MiB；未开启新的登录渠道或保存凭据。
- 仍使用 #41 上载的原始冻结候选，执行 `systemd-run --wait --pipe --collect --unit=amadeus-ecs-smoke-1222 --working-directory="$PWD" -p User=nobody -p NoNewPrivileges=yes -p ProtectSystem=strict -p ProtectHome=yes -p ReadWritePaths=/tmp -p MemoryMax=256M -p CPUQuota=100% -p IPAddressDeny=any -p IPAddressAllow=localhost /usr/bin/python3 -B -X utf8 -m research.clients.web_host_smoke --bundle Amadeus-Web-Host-Candidate.zip --sha256 16459ab019ceee6ec77906dfab3c32eeffa742a7d6d90db02b06855b47acd714 --openssl /usr/bin/openssl`。

## 验证与限制

- 真实 ECS Workbench 屏幕确认返回 `ok:true`、相同散列、35 文件、独立登录与撤销、三段 24960 PCM 帧、重启后数据保留；systemd 状态 success，退出码 0，运行 2.792 s、CPU 1.246 s、内存峰值 31.8 MB（swap 0 B）。`systemctl show ... -p LoadState -p ActiveState -p SubState` 后为 not-found / inactive / dead。未长期启动服务，无公网、未使用真实资料或真实模型。此内存数字只覆盖合成单主机 smoke，不是实际语音容量或长期压力结果。

## 断点与下一步

- 各子路和整仓回归均已完成，用户批准的独立 ECS 常驻演练见 #48。只有获得确切网络范围、可信证书、外部 API 预算与数据授权才进行真正服务验收；不将旧浏览器候选代理到公网。

### 第二阶段：API 接线与真实 ECS 合成回归

- [#43 文字适配](2026-12-22-43-cloud-text-api.md) 11 项 + 原算力 14 项通过；[#44 语音适配](2026-12-22-44-cloud-tts-api.md) 10 项 + 原播放/接续 20 项通过；[#45 受限常驻演练](2026-12-22-45-ecs-service-rehearsal.md) Windows 3/4（Linux 项跳过）、WSL 4/4；[#46 私域路线](2026-12-22-46-private-access-plan.md) 明确现场接入。追加 [#47 浏览器同库 mTLS 链](2026-12-22-47-private-browser-chain.md)，Windows 4/4、WSL 1/1；真实两个业务库写读及撤回迟到修改，不等价真实跨机。
- 本轮新增 `amadeus/web_api_preview.py`、`tests/test_web_api_preview.py`、[云端 API 回环候选](../云端API回环候选.md)；`web.py` 内部仅明确候选允许 API 注入，`web_voice_session.py` 在当前票尚未排空时保留 API 状态以免最后一个允许的片段被意外打断，Web 标注 API 配置与合成路线，默认原入口不改变。测试通过 Windows 与 WSL 各 2/2；没有真实 API、费用或私人数据。Web 组首次 182 项中 181 通过，旧打包器静态闭包测试发现共享 Web 源码直接引用可选 API；修复为仅新候选工厂核验具体类，旧打包器不引入可选模块。修后旧打包器+API 集成 9/9。
- 用 Workbench 将 `build/Amadeus-ECS-Api-Synthetic-Test.zip` 上传 ECS `/tmp`。白名单 41 文件，183532 B，SHA-256 `30a94d859727bd14df48825a5918c999cfa7b2634afca9081c523a67ccbc8937`。包含当前 API 适配器及合成用例，不含私人数据、实际凭据、模型或角色。远端核对散列 OK，在同一 systemd 权限约束（附 RuntimeMaxSec=60）中运行 `python3 -B -X utf8 -m unittest tests.test_web_api_preview tests.test_web_cloud_text.TestCloudText tests.test_web_cloud_tts -q`，22 项通过，2.594s；systemd runtime 2.966s、CPU 1.048s、内存峰值 48.4M，退出码 0；随后单位 not-found/inactive/dead。此包是静态闭包修复前的代码快照，真实 ECS 合成测试通过不替代修后本机回归；无实际联网、无常驻业务进程。
- 现已获用户 Workbench 权限，上传仅限合成程序；下一步单独批准专用 systemd 安装（既有主机 #45 运维包），再准备私网与服务商实际测试。

- 修复可选 API 打包依赖后整仓 983 项、981 通过、2 平台项跳过（199.034s），402 份文档与66项决策、Git diff 检查通过。真实 ECS 常驻演练另见 [#48](2026-12-22-48-ecs-service-live-rehearsal.md)，已停止；仍无真实 API/移动网或生产数据。
