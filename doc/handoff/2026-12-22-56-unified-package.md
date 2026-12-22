# 2026-12-22 · 统一 Web 候选白名单包装与净目录验收

状态：已完成

## 任务与基线

- Dot 子代理，feat/plan-history@ba7fe80；接续 [#50 集成](2026-12-22-50-unified-web.md)。开工时无暂存、13 条已跟踪修改、104 条未跟踪状态，全部保留。索引由主代理登记，不暂存或提交。
- 在备案期间仅准备能交付的离线源码与便携验收包，禁止公网、真实收费 API、数据上传、云端安装。既有冻结候选不修改。

## 改动与决定

- 阶段一：`tools/build_web_unified.py` 对 54 个命名 Python 模块和 6 个固定 HTML/JS/CSS 文件做显式白名单、换行规范化、逐文件摘要和静态包内依赖检查；文件读取拒绝链接，碰到可辨认的私钥头/常见 API Key 拒绝打包（不代表一般秘密扫描保证）。不打包本机设置、证书/私钥、SQLite、模型、Live2D、用户数据、生产/代理配置、安装与自启脚本。mTLS 证书文件检查实际依赖若干 P9 模块，所以含相应源码，入口仍只有本轮指定的 `amadeus.web_unified`。同输入相同字节，目标文件已存在则拒绝覆盖。
- 阶段二：`research/clients/web_unified_package_smoke.py` 从核验过的 ZIP 提取到新目录，禁用 PYTHONPATH/用户 site，独立启动云/电脑两个真实回环 HTTPS 程序；每次生成临时合成证书、随机测试登录口令、独立 AMU1 库和本地预算账本。控制器从源码仓库运行，**业务进程仅从包内运行**。回环端口与进程在结束时关闭，仅清理自己的临时目录。
- 阶段三：锁定 [统一入口说明](../统一浏览器回环候选.md) 对应的源码候选，包含 #53 浏览器查找、#54 预算、#55/57 本机记忆检查及 #52/#58 可选供应商适配，排除独立的角色资源预检、Nginx 及实际模型。运行 ZIP：`build/web-unified-candidate/816106f08da15cba/Amadeus-Unified-Loopback.zip`，**694216 B / 61 文件**（含 MANIFEST.json），SHA-256 `816106f08da15cbaebafdf31f20252f43295291e11202c1d134aa2890721f3fe`。
- 阶段四：另增 `tools/build_web_unified_acceptance.py`，将同字节运行 ZIP、经复用的源码校验器/验收器/一次性测试证书辅助代码做成 Python zipapp。通过 `research/clients/web_tls_fixture.py` 抽出原测试证书生成代码，测试保留兼容导入。外包 `build/web-unified-acceptance/450865ff1d74dbe6/Amadeus-Unified-Acceptance.zip`，**740018 B / 10 文件**，SHA-256 `450865ff1d74dbe6a462f1bd22c38d7c83ffb94241f103ee2c81bdfc3393955a`；内部对运行包额外钉住其独立摘要。运行时不依赖项目仓库或第三方 Python 包，只需本机 Python 与可执行 OpenSSL。不带授权演练选项时仅输出帮助，无后台任务。

## 验证与限制

- Windows 与同一电脑的 Ubuntu WSL 独立构建结果 SHA 一致；同一个锁定的运行 ZIP 在两者空目录各完成一次正式验收。验证匿名会话被拒、可信 TLS 登录、错误 CA 拒绝、Mock 对话、双语语音排空 **24960 PCM 帧**、模拟日程与回复的原 ID 经 mTLS 到另一独立进程、单机重启仍可查、跨进程耗尽后拒绝、浏览器不能走内部算力路径。登录本机才可读取记忆检查页面，`--no-local-memory` 后该入口拒绝。该验收不宣称已走真实外网、供应商推理、手机屏幕或声学设备。
- 最终**外包**也在 Windows/WSL 分别复制到仅有该 ZIP 的目录，校验外部 SHA 后使用 Python `-I -S -B -X utf8`（隔离路径与 site）直接执行，`--rehearse` 流程返回相同内包摘要和 24960 帧，临时目录回收后只剩原外包。两个平台均未修改系统信任、开启公网、启用付费或安装服务。WSL 提示既有 localhost 代理设置不可镜像，不影响回环验收。
- `python -B -X utf8 -m unittest tests.test_web_unified_package tests.test_web_private_tls -q`：Windows 12/12，WSL 12/12（4 个构建与完整性检查，8 个原 TLS 回归）。子代理未单独重跑整仓，由主控汇总。此验收不包括当期公网备案审核、DNS/域名、真实外网证书、2GB ECS 实测此新包、用户资料或费用上限。
- 开工阶段的 3 项打包单测及临时候选预演与最终锁定包结果区分；最终摘要、同版独立复验以上面为准。

## 断点与下一步

- 本任务已收尾，无运行服务。运行 ZIP 与验收 ZIP 均位于被忽略的 build 目录，均未上传；移除它们不会改变默认入口。尚未对冻结产物做真实 ECS 操作。
- 在已核对外包独立 SHA 的新目录，普通无特权用户可执行 `python3 -I -S -B -X utf8 Amadeus-Unified-Acceptance.zip --rehearse --openssl /usr/bin/openssl`。命令仅用于获准的合成回环验收，不是部署。正式 ECS 复验、DNS、安全组、正式证书与真实 API 另行授权。
- 下游需固定 **运行包** 的 SHA，而不是把验收包用于运行。仓库校验入口：`python -m tools.build_web_unified check --bundle <运行 ZIP> --sha256 <上述运行包摘要> --extract <尚不存在的目录>`。验证通过后只将合成数据送入该候选；公共入口继续遵守边缘门禁。