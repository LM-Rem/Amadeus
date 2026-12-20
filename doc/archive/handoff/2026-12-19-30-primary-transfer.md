# 2026-12-19 · 单主迁移与回退

状态：已完成

## 任务与基线

Codex，feat/plan-history，747e07d。承接[29](2026-12-19-29-offline-sync.md)的 17 个未暂存和 6 个未跟踪文件，无暂存，全部保留。成品目标本段验证 P9 主库切换不双写、旧快照不复活、反向迁移保留增量。

## 改动与决定

沿用临时合成环境，真实用户库和部署不变。新增 amadeus/p9_transfer.py、p9_failover.py、tests/test_p9_transfer.py、test_p9_window.py、[ADR 0012](../../adr/0012-P9本机单主切换.md) 与本记录，均未跟踪。修改 p9_lab、p9_ledger、p9_replica、p9_window 及入口、协议、设计、运维、路线和验收说明。原未提交工作保留，无暂存、提交或推送。关闭双端窗口即可清理临时库，原单库命令仍可运行。

## 验证与限制

空账本迁移通过。首轮 18 项 P9 中过期凭据 POST 在 Windows 出现 WinError 10053，调整为读完有界正文再验证凭据和解析，连续复测通过。

Amadeus-P9-Lab.cmd --transfer 实跑通过，两次迁移、5 个接受事件、旧端点拒绝、离线改期和撤销不回流。27 项 P9 专测通过，含 25 次过期 POST、并发冻结、故障关闭和重启。另增隐藏 Tk 窗口测试通过，验证切换不提交草稿、删除后回退和恢复旧快照。最终沙箱外 python -m unittest discover -s tests -v 通过 335 项，88.784 秒。python tools/check_docs.py 通过 84 份文档、66 项决策，两种 git diff --check 通过。

未验证真实断电、整盘回滚、跨机网络分区、安卓真机、云服务、密钥管理与加密备份。共享控制库故障会阻止迁移，服务按有界样本全量比对，不能据此估算生产吞吐量。未做人眼界面验收。

## 断点与下一步

本机演练收尾，无运行中任务。建议下一步转向实际 Pocket 使用链路，从 clients/android/pocket/org/amadeus/pocket/AgendaDraft.kt 与 amadeus/phone_memory.py 开始核对离线改期草稿、撤销后缓存清理和持久化回执，优先验证删除后重连和私密切换。真实部署、数据上云和切主仍需单独授权。
