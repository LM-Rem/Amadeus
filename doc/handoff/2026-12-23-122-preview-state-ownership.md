# 2026-12-23 · 预览数据目录归属与跨进程独占

状态：已完成

## 任务与基线

- Dot 子代理 GPT-6.2 Astra Ultra，feat/plan-history，起始 9e25e5d；接续本批 [#115](2026-12-23-115-parallel-core-coordination.md)、[#119](2026-12-23-119-web-recovery.md)。交叉审查发现合成预览与日用云服务共用 AMF1，旧预览参数可能误选日用库并改变会话。
- 本项只维护新守卫与专项测试；主代理负责日用和预览入口接线、默认目录和索引。保留其他代理未提交工作；没有操作公网或真实私人资料。

## 改动与决定

- [预览归属守卫](../../amadeus/web_preview_guard.py) `guard_preview_directory(state_dir)` 只接受新目录、空目录或本预览已登记的原目录。拒绝未标记非空目录，拒绝恢复/检查/PC 目录、路径别名/重解析点、硬链接及不完整业务对库。拒绝不接触原库、会话或设置内容。
- `preview122.owner` 绑定目录身份与规范位置，复制标记不授予另一个目录权限。在整个 `open_preview` 生命周期持有 POSIX flock / Windows 字节范围锁；第二个进程拒绝，关闭后可重开。不主动迁移、清除或覆盖旧预览数据。标记用于防止误选，并非对抗控制本机账户的人。
- 主代理已将 [open_preview](../../amadeus/web_live_preview.py) 与默认启动器接入，默认换全新 `Amadeus-Live-Preview-v122`；[生产 live](../../amadeus/web_daily_live.py) 在进入业务库前反向拒绝预览标记。旧预览和原日用的数据库、会话没有迁移或被重置。
- 回退：保留各目录及标记，避免退回能误接管日常库的旧入口；如只需清空合成演练，用另一个全新私有目录，不改变现网配置。

## 验证与限制

- [专项](../../tests/test_web_preview_guard122.py)：Windows 实际 9 通过、1 Linux 专属跳过；WSL 非 root 10/10。两平台均验跨进程排它/释放、复制标记不能绑定、错误预览在打开设置/业务库前拒绝且原字节不变、路径别名、硬链接及部分对库拒绝。Windows 测试在释放字节锁后再核对内容，不为测试放宽锁。
- 两平台均从真正的 `open_preview` 登录隔离 HTTPS、创建日程、停服后同端口重开，旧预览会话仍可读该日程。Linux 生产 `open_live_service` 指向合成预览时拒绝，没有生成数据库。仅临时合成口令和证书，外部提供商不参与。
- WSL `python3 -B -X utf8 -m unittest -v tests.test_web_preview_guard122 tests.test_web_live_recovery119` 21/21；Windows `python -B -X utf8 -m unittest -v tests.test_web_preview_guard122` 9 通过/1 跳过；文档门当次 505 份/66 决策、链接 JSON 通过；git diff --check 退出 0。整仓由 #115 统一验证。
- 不是线上发布、异机/网络盘/异常断电验收；将预览放在用户私有本地磁盘。Windows 使用操作系统继承的 ACL，不声称已主动重写目录权限。旧版无此守卫的独立二进制不在保护范围。

## 断点与下一步

- 交叉审查结论：正式服务目录锁→业务对库守卫→同一个 `server.replica` 挂载独立 mTLS 监听，顺序正确；#119 恢复后当前服务用旧目录或旧登录均拒绝。另将优雅关停期间待完成浏览器 handler 的生命周期风险单独告知 #115 统筹。#116 云端显式 Python 接线不是生产配置/已部署的公网同步。
- 专项已完成，现场无需用户操作。需要复验时从新空目录跑上面的 Linux/Windows 测试。
