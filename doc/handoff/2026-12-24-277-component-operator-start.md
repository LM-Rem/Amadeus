# #277 分量双端日用启动控制面候选

状态：已完成

## 任务与基线
- 承接 #276 已有正式 AMF1 对齐52事件及本人双端互证、接受两端同时回退限制的决定。停写、冷备、实际转换和上线仍未授权。
- 承接 #260 合成双进程真实HTTPS/mTLS，#270 正式签名验证，#273 双域见证开发。只新增独立 operator 配置、干跑及合成启动入口、测试；不改冻结 #271、真实服务、源数据或凭据，不 SSH、部署或付费。

## 改动与决定
- 新增 `amadeus/web_component_operator_host.py`、`tests/test_web_component_operator_host277.py`、`Amadeus-Component-Operator-Preview.ps1`、`deploy/component277/{pc-formal-plan.example.json,cloud-formal-plan.example.json,amadeus-component-cloud.service.example}`，见[分量双端启动操作控制候选](../分量双端启动操作控制候选.md)。源码独立，无变更 #260/#245/#271 冻结或正式入口。
- 机主14:39另选 all_eligible（全部合格合法、未撤回独立用户原话；日程/撤回保留，旧助手归档审查不入模），只绑定策略，待实际批准的分类/选择摘要、清单未核验也未读取真实正文。正式 config 纯词法审核新 pair/epoch、PC/云端角色、本机/双端凭据路径、独立目录、固定回环端口/两 pin、发布、旧原件及冷备、旧 QQ 原四账本及冷备、真实激活/互证证明路径。正式 plan 永远 actual_verified=false；formal-start 在配置所指路径/模型/口令访问之前硬拒。支持静态标记已存在的可信 PC本机/PC Bridge 模型、F1/认证电脑音色、SenseVoice、本机视觉/固定角色包与记忆选项接线，但本轮真实能力**均未激活**。Web API、QQ、公网恢复另行许可。
- 合成根严格局限专用 amadeus-277-* 当前系统临时目录及 pair/epoch 合成标志、全部目标文件路径在根内。合作旧 fixture 写者持同一 OS lease 时不能 freeze；只有已存在的合成旧业务/同步、独立冷备及原QQ四账本逐字节哈希和文件身份吻合才写永久旧栅栏，明确 select 策略合成标记、选择摘要与合成 release 文件 bytes 及新双端 #260 水位一同绑定精确 plan digest；不自动升槽、不删除旧栅栏、不创建缺失/损坏的新库。新旧 OS lease 持续保护，phase failure/STOP 不解除旧栅栏；旧源或冷备漂移、旧QQ篡改即拒后续浏览器或同步。合成锁和同机 witness 只是实测的 rehearsal，不是真实两端 AMF1 停写锁、实际真实发布包的运行身份或 #273 签权双物理域连接证据。
- 既有共享日用 UI 与 mTLS 真回环独立进程，启动时浏览器首先503；PC 显式 SYNC，真实往返连续两次水位相等后才开放，两端重启均重新要求 fresh。只可运行合成固定模型，拒真实计算/media/provider。PC PowerShell 与 ECS systemd 仅干跑/合成使用，systemd example 的 formal-start 刻意硬拒，未安装或启动任何 unit。

## 验证与限制
- 最终 Windows、Ubuntu WSL 各11/11（46.545秒、43.587秒；#277 6项、#260 5项）：`python -B -X utf8 -m unittest tests.test_web_component_operator_host277 tests.test_web_component_synced260 -q`。独立子进程、真实 mTLS、初启/重启两次确认浏览器才开放、实际日用 HTTPS CSS页面、登录、电脑聊天原话在云端查看；关闭重启数据仍在，四个真实格式合成旧QQ账本 SHA 不变且原日用次数1/16保留，旧收据已完成不变。错误pin、布局/冷备差异、合成旧 writer锁冲突、旧源漂移、选择摘要变化、release/plan 改动、inspection-only、缺 native 库、跨根路径、假真实模型开关或真实配置启动拒绝。首轮5/6里唯一失误是 HTTP JSON Unicode 转义测试断言，改解析后最终全部过。
- 两个正式样例用 Windows CLI plan 实测均 production_allowed=false、startup_token=null、配置所指文件未打开、选择实际未证、实际双域/旧写者/冷备未证；PowerShell 启动模板 AST 解析通过；实际 systemd 未安装、未启动。本机执行端曾短时断开，重新 attach 后继续并完成双平台验证。
- 未使用真实源/凭据/模型/用户文件、未 SSH、未实际停机冷备/部署、公网/QQ/云API/付费全部0。真实原有服务保持不变。文档检查706份/66项决策、本地链接与JSON通过，Git diff/cached check 无错误（仅已有CRLF提示）。

## 断点与下一步
- 当前阶段完成后按本人要求停下，不再开启新任务。主控统一登记、回归与 #278 最终冻结。正式切换仍须明确分次批准真实旧写者停写和在途分类、双端冷备、真实分类/选举 manifest、离线转换/旧撤回保留、新包及配置验证、#273 真双端互证及 fresh cold boot、owner 签权 activation，任意实际文件读/部署/外部通道和收费恢复需各自授权。无真实 activation、真实双端风险接受不等于新写者许可；双端及证明同时回退局限必须保留。
