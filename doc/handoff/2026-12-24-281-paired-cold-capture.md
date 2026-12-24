# 双端冷备与影子移交 #281

状态：已完成

## 任务与基线

- Dot 子代理，feat/plan-history cb2dc4a。承接 #252/#258/#264/#270/#276/#277/#278。用户选择 all_eligible、双端互证；未许可实际停写、冷备正文读取、转化、上线或收费。工作区原有修改均保留，未提交或推送。

## 改动与决定

- 新增 `amadeus/web_component_cold_capture.py`、`tests/test_web_component_cold_capture281.py` 和[双端普通记忆冷备采集与影子移交](../双端普通记忆冷备采集与影子移交.md)。正式工具仅显式指定已有目录和两个不同的实际维护授权编号，不发现电脑或服务器、不开 SSH、服务、模型或外部通道。
- 双机分别在已停写的 AMF1 原业务与同步库上加 SQLite 保留锁，云另含 QQ 的 inbox/dialogue/proactive/daily_cloud。每个节点用独立 spawn 守护进程持有全部 `BEGIN IMMEDIATE`，不写原件；文件复制、摘要、元数据查询在另一个进程进行，避免 POSIX 同进程其它描述符关闭丢锁。核对原有配对身份、相反水位、当地UTC+8日期、双方新会话随机数和两个批准号；双向交换 ready/prepared 文件，封存前保持内核锁及文件身份，逐SHA原件、冷备、原件复检。校验后拒输出生产 READY。冷备不含凭据或无关文件，QQ实际旧库保持权威，不因迁移改变去重或日用计数。
- `verify_pair(cloud_cold, pc_cold, *, expected_approval)` 仅验证两份受控冷备、互绑回执及身份/水位，输出 `pair_capture_sha256`、八组 `files_sha256`、`shadow_markers` 与 `production_cutover_allowed=False` 供 #282 使用。CLI stdout 仅阶段/错误，无路径、身份、正文或原始摘要。文档明确 Win ACL 由可信操作员独立核查；互证 JSON 不等于本人签名、停机实证或正式激活许可。

## 验证与限制

- Windows Python 3.13.5 与 Ubuntu WSL 最终各22/22（8.628s、9.201s）：`python -B -X utf8 -m unittest -q tests.test_web_component_cold_capture281 tests.test_web_component_offline_migration252 tests.test_web_component_migration_runbook258`。7项专项：两实际独立合成 CLI/独立保留锁、8个库全部拒另一连接写入、冷备前后原件及QQ账本逐SHA一致、两条合格独立原话 all_eligible 成功生成新 s5 inspection-only、旧助手0、原 QQ 云次数1/16；拒篡改的QQ冷备、忙锁时不留下部分锁、身份/过期nonce不一致、半途退出、崩溃后锁释放、嵌套或复用旧目录。相邻 #252/#258 覆盖撤回墓碑、历史日程版本、同水位不同数据、未确认/不确定旧队列等拒绝。文档检查712份/66项决策、本地链接和 JSON 通过。未因此重跑整仓。
- 两组校验均为合成临时数据、同设备独立进程；未操作实际 PC/ECS、旧历史正文、敏感凭据、模型、APK、公网服务或收费API。真实主机上的 ACL、进程停写及自启抑制、外围状态/密钥配对安全保全、跨物理主机受保护传输、真实 JSON 授权签名、真实数据规模与双端恢复均未核验，不能用本工具证明；不复制登录/旧配对密钥，另需保障原地持续可用。

## 断点与下一步

- 源码及接口已交主代理/#282，所有合成测试进程已结束。维护窗口到来需确认全部实际旧入口（含 QQ）已按独立授权停止且不能自动复起，双端先重新同步确认后才冻结，不能使用 #276 旧观测代替当次核对。另批准捕获、迁移影子正文核验与 all_eligible 精确选择、转换，受控传输与后续启动独立批准。任一阶段失败保留旧权威，不自动恢复旧写者、不开放新写者。