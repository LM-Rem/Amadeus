# 当前交接

先读[项目速览](../项目开发路线图.md)与[维护约定](../../AGENTS.md)。下表保留近期记录和原状态未结的旧断点。旧状态不代表任务仍在执行或已获授权。按分支和主题只读最近相关记录，必要时再查[历史索引](../archive/handoff/README.md)。

新记录登记在表首。超过 10 条近期已完成记录时，将更早的已完成记录移至归档并同步索引和相对链接。未结记录继续保留。每条只登记一次。

|记录|分支|执行方|范围|
|---|---|---|---|
|[前向升级操作规划 #334-ops](2026-12-25-334-release-ops.md)|feat/plan-history|Dot 子代理|进行中：阶段及交换验证|
|[固定新槽离线计划 #334-prepare](2026-12-25-334-prepare.md)|feat/plan-history|Dot 子代理|进行中：新固定计划摘要|
|[可信低交互安装准备 #334](2026-12-25-334-install-preparation.md)|feat/plan-history|Dot + 子代理|进行中：离线准备与阶段编排|
|[严格候选构建 #333-package](2026-12-25-333-package.md)|feat/plan-history|Dot 子代理|已完成：固定基底、精确差异与独立验槽|
|[可信前向运行宿主 #333-host](2026-12-25-333-release-host.md)|feat/plan-history|Dot 子代理|已完成：双平台2/2及双回执|
|[固定前向升级选择器 #333-selector](2026-12-25-333-selector.md)|feat/plan-history|Dot 子代理|已完成：双平台实际合成运行|
|[前向升级离线签发 #333-sign](2026-12-25-333-sign.md)|feat/plan-history|Dot 子代理|已完成：单恢复口令独立签发|
|[严格双槽配置核验 #333-install](2026-12-25-333-install-review.md)|feat/plan-history|Dot 子代理|已完成：严格差异与哈希校验|
|[2026-12-25 · 可信原位代码升级入口 #333](2026-12-25-333-trusted-release-upgrade.md)|feat/plan-history|Dot + 子代理|已完成：双平台冻结及真实合成回环|
|[2026-12-24 · #321冻结基底与离线版本打包 #332-package](2026-12-24-332-package.md)|feat/plan-history|Dot 子代理|已完成：确定性双平台冻结|
|[2026-12-24 · 已启用双端槽的原位前向升级评估 #332](2026-12-24-332-forward-upgrade-plan.md)|feat/plan-history|Dot 子代理|已完成：核心合成验证，host待集成|
|[2026-12-24 · 正式冷启动传输竞态修复 #332-transport](2026-12-24-332-transport.md)|feat/plan-history|Dot 子代理|已完成：冷启传输合成21/21|
|[2026-12-24 · 正式双端签名消息时钟偏差 #332-clock](2026-12-24-332-clock-skew.md)|feat/plan-history|Dot 子代理|已完成：时钟专项及旧互证17/17|
|[2026-12-24 · 实际互证稳定性修复与前向升级评估 #332](2026-12-24-332-stable-peer-upgrade-assessment.md)|feat/plan-history|Dot + 子代理|已完成：离线修复、前向核心与冻包|
|[2026-12-24 · 正式双端首次内部启动 #331](2026-12-24-331-real-internal-start.md)|feat/plan-history|Dot|待用户：真实互证通过后时钟漂移退出|
|[2026-12-24 · 实际内部签发及登记 #330](2026-12-24-330-real-signed-enrollment.md)|feat/plan-history|Dot|已完成：双端签发与日用凭据绑定|
|[2026-12-24 · 正式双端候选及运行证据 #329](2026-12-24-329-real-candidate-and-evidence.md)|feat/plan-history|Dot|已完成：双端候选及真实身份准备证据|
|[2026-12-24 · 双端正式固定信任及候选计划 #328](2026-12-24-328-real-trust-and-plan.md)|feat/plan-history|Dot|已完成：实际双端固定信任及计划|
|[2026-12-24 · 正式旧库退休与候选准备 #327](2026-12-24-327-real-retirement-preparation.md)|feat/plan-history|Dot|已完成：双端正式原件退休及配置审阅|
|[2026-12-24 · 实际离线选择与转换 #326](2026-12-24-326-real-offline-conversion.md)|feat/plan-history|Dot|已完成：双端真实离线转换与独立重演一致|
|[2026-12-24 · 实际双端审核副本与来源核验 #325](2026-12-24-325-real-shadow-inspection.md)|feat/plan-history|Dot|已完成：真实双端来源核验一致|
|[2026-12-24 · 实际双端停写及冷备 #324](2026-12-24-324-real-paired-cold-capture.md)|feat/plan-history|Dot|已完成：双端八库停写封存|
|[2026-12-24 · 正式安装非停机准备 #323](2026-12-24-323-formal-install-preparation.md)|feat/plan-history|Dot|已完成：双端安装准备、权限和回环|
|[2026-12-24 · 真实双口令身份与证书准备 #322](2026-12-24-322-real-managed-identity-preparation.md)|feat/plan-history|Dot|已完成：真实双口令身份及通信证书|
|[2026-12-24 · 双端前向续期 #320](2026-12-24-320-forward-renewal.md)|feat/plan-history|Dot 子代理|已完成：合成核心，实际入口待接|
|[2026-12-24 · ECS 自动凭据托管 #317](2026-12-24-317-ecs-managed-credentials.md)|feat/plan-history|Dot 子代理|已完成：WSL七项及真实systemd|
|[2026-12-24 · PC 自动凭据托管 #316](2026-12-24-316-managed-pc-credentials.md)|feat/plan-history|Dot 子代理|已完成：真实DPAPI与互证|
|[2026-12-24 · 个人双口令离线恢复控制面 #315](2026-12-24-315-personal-recovery.md)|feat/plan-history|Dot 子代理|已完成：双平台4/4|
|[2026-12-24 · 两口令简化独立验收 #318](2026-12-24-318-two-password-acceptance.md)|feat/plan-history|Dot 子代理|已完成：双端联合专项|
|[2026-12-24 · 个人版安全操作简化 #319](2026-12-24-319-personal-security-simplification.md)|feat/plan-history|Dot|待用户：#321双平台候选通过|
|[2026-12-24 · 真实双端TLS证书准备 #314](2026-12-24-314-real-tls-preparation.md)|feat/plan-history|Dot|暂缓：简化个人凭据|
|[2026-12-24 · 正式成品日用衔接候选 #312](2026-12-24-312-formal-feature-parity-candidate.md)|feat/plan-history|Dot|已完成：293文件双平台冻结及空槽|
|[2026-12-24 · 公网ASR与手动云确认 #313](2026-12-24-313-formal-edge-optin.md)|feat/plan-history|Dot|已完成：WSL真实边缘10/10|
|[2026-12-24 · 共用Web独立云文字 #311](2026-12-24-311-shared-web-paid.md)|feat/plan-history|Dot 子代理|已完成：独立手动云文字与WSL15项|
|[2026-12-24 · 离线TLS证书工具 #304](2026-12-24-304-offline-tls-workflow.md)|feat/plan-history|Dot|已完成：双平台TLS准备专项|
|[2026-12-24 · 真实部署编排 #305](2026-12-24-305-formal-cutover-runbook.md)|feat/plan-history|Dot|已完成：双平台4/4运维规划|
|[2026-12-24 · 正式IP HTTPS边缘 #306](2026-12-24-306-formal-ip-edge.md)|feat/plan-history|Dot|已完成：WSL实际反代7/7，Win3+4平台跳过
|[2026-12-24 · 正式本机长期记忆 #307](2026-12-24-307-formal-memory-runtime.md)|feat/plan-history|Dot|已完成：正式本机长期记忆双平台51/51|
|[2026-12-24 · 可信双端语义召回 #308](2026-12-24-308-remote-semantic-recall.md)|feat/plan-history|Dot|进行中：完整日用部署准备|
|[2026-12-24 · 正式Live2D与感知 #309](2026-12-24-309-formal-media.md)|feat/plan-history|Dot|进行中：完整日用部署准备|
|[2026-12-24 · TLS准备工具冻结 #310](2026-12-24-310-tls-preparation-candidate.md)|feat/plan-history|Dot|已完成：双平台TLS准备专项|
|[2026-12-24 · ECS节点身份登记 #303](2026-12-24-303-ecs-cloud-identity.md)|feat/plan-history|Dot|已完成：ECS本机身份及ACL公开验证|
|[2026-12-24 · OWNER RIGHTS兼容 #300](2026-12-24-300-owner-rights-identity.md)|feat/plan-history|Dot|已完成：身份ACL专项|
|[2026-12-24 · 身份ACL修复候选冻结 #301](2026-12-24-301-identity-acl-candidate.md)|feat/plan-history|Dot|已完成：身份ACL专项|
|[2026-12-24 · 原生整仓两项纠错 #302](2026-12-24-302-native-regression-fix.md)|feat/plan-history|Dot|已完成：两项纠错专项通过|
|[2026-12-24 · 本机身份登记 #299](2026-12-24-299-pc-identity-enrollment.md)|feat/plan-history|Dot|已完成：三身份与ACL公开核验|
|[2026-12-24 · 独立新版OpenSSL #298](2026-12-24-298-trusted-openssl-preparation.md)|feat/plan-history|Dot|已完成：官方归档SHA及合成签验通过|
|[2026-12-24 · 正式日用功能衔接候选 #297](2026-12-24-297-daily-parity-candidate.md)|feat/plan-history|Dot|已完成：279文件双平台冻结，另有2项整仓纠错|
|[2026-12-24 · 语义回归和冻结包审计 #296](2026-12-24-296-semantic-regression-audit.md)|feat/plan-history|Dot 子代理|已完成：双平台55/55及历史冻结包专项|
|[2026-12-24 · Web+QQ同一算力桥 #293](2026-12-24-293-shared-web-qq-worker.md)|feat/plan-history|Dot 子代理|已完成：共用计算与独立撤权|
|[2026-12-24 · QQ旧自动媒体与主动跟进恢复 #294](2026-12-24-294-formal-qq-media-proactive.md)|feat/plan-history|Dot 子代理|已完成：媒体、跟进、费用及固定安装专项|
|[2026-12-24 · 初始机主身份操作助手 #295](2026-12-24-295-identity-workflow.md)|feat/plan-history|Dot 子代理|已完成：机主身份简化与双平台专项|
|[2026-12-24 · 正式QQ入口候选冻结 #292](2026-12-24-292-qq-entry-candidate.md)|feat/plan-history|Dot|已完成：274文件双平台冻结与空槽|
|[2026-12-24 · 正式安装只读预检 #291](2026-12-24-291-production-install-preflight.md)|feat/plan-history|Dot|已完成：两端52事件、原权限及OpenSSL检查|
|[2026-12-24 · QQ日用入口装配 #290](2026-12-24-290-formal-qq-entry.md)|feat/plan-history|Dot 子代理|已完成：双平台专项与WSL联合5/5|
|[2026-12-24 · QQ双域额度与去重水位 #289](2026-12-24-289-dual-qq-checkpoint.md)|feat/plan-history|Dot 子代理|已完成：双平台3/3+1/1，QQ独立双域水位|
|[2026-12-24 · 正式本地与云通道 #286](2026-12-24-286-formal-web-routes.md)|feat/plan-history|Dot 子代理|已完成：双平台10/10，明确可选桥接云文字|
|[2026-12-24 · 联合验收 #287](2026-12-24-287-joint-acceptance.md)|feat/plan-history|Dot 子代理|已完成：真双进程联合与非root专项|
|[2026-12-24 · 迁移成品候选装配 #288](2026-12-24-288-candidate-provision.md)|feat/plan-history|Dot 子代理|已完成：双平台18/18及3/3，冷源重演独立装配|
|[2026-12-24 · QQ正式接管 #285](2026-12-24-285-qq-formal-takeover.md)|feat/plan-history|Dot 子代理|已完成：双平台16/16，原QQ四账本保留|
|[2026-12-24 · 正式分量记忆迁移与上线准备 #284](2026-12-24-284-formal-component-transition.md)|feat/plan-history|Dot|已完成：双平台核心冻结与独立空槽|
|[2026-12-24 · 正式操作入口 #282](2026-12-24-282-formal-operator-entry.md)|feat/plan-history|Dot 子代理|已完成：双平台11/11与日用内部入口|
|[2026-12-24 · 正式迁移验收审计 #283](2026-12-24-283-migration-acceptance-review.md)|feat/plan-history|Dot 子代理|已完成：Win6+1跳过/WSL7，旧路径栅栏与故障恢复|
|[2026-12-24 · 正式双域运行门禁 #280](2026-12-24-280-formal-dual-runtime.md)|feat/plan-history|Dot 子代理|已完成：加强双平台12/12，正式签发、恢复同步与互证|
|[2026-12-24 · 双端冷备与影子移交 #281](2026-12-24-281-paired-cold-capture.md)|feat/plan-history|Dot 子代理|已完成：双平台22/22，持锁采集与影子转换|
|[2026-12-24 · 真实日语与负例复验 #279](2026-12-24-279-targeted-memory-acceptance.md)|feat/plan-history|Dot|已完成：人工3/3，目标第2候选入模|
|[2026-12-24 · 两端操作启动候选 #277](2026-12-24-277-component-operator-start.md)|feat/plan-history|Dot 子代理|已完成：双平台11/11及正式干跑，启动硬拒|
|[2026-12-24 · 终身记忆成品双域过渡候选 #278](2026-12-24-278-component-ready-candidate.md)|feat/plan-history|Dot|已完成：双平台离线冻结与验收，按本人要求暂停|
|[2026-12-24 · 回忆证据预算优先 #275](2026-12-24-275-recall-evidence-budget-priority.md)|feat/plan-history|Dot 子代理|已完成：双平台48/48，真实日语复验通过|
|[2026-12-24 · 在线见证协议 #273](2026-12-24-273-online-independent-witness.md)|feat/plan-history|Dot 子代理|已完成：双平台7/7，双域互证与独立域备选|
|[2026-12-24 · 空闲语义索引维护 #274](2026-12-24-274-semantic-idle-maintenance.md)|feat/plan-history|Dot 子代理|已完成：双平台10/10，空闲索引与撤回|
|[2026-12-24 · 原正式双端补齐同步 #276](2026-12-24-276-production-amf1-sync-preflight.md)|feat/plan-history|Dot|已完成：两端52事件，原配对确认齐，QQ额度未重置|
|[2026-12-24 · 多模态有据来源原型 #272](2026-12-24-272-component-media-source.md)|feat/plan-history|Dot 子代理|已完成：Win/WSL25/25，独立图片加密/撤回原型|
|[2026-12-24 · 正式激活验证器 #270](2026-12-24-270-formal-activation-verifier.md)|feat/plan-history|Dot 子代理|已完成：Win/WSL27/27，生产激活仍硬拒|
|[2026-12-24 · 可信Token计量 #268](2026-12-24-268-verified-token-meter.md)|feat/plan-history|Dot 子代理|已完成：双平台9/9，默认保守|
|[2026-12-24 · 分量语义与成品许可候选 #271](2026-12-24-271-component-semantic-candidate.md)|feat/plan-history|Dot|已完成：Win/WSL同摘要及完整空槽，真实联合人工4/5|
|[2026-12-24 · 多语义端到端验收准备 #269](2026-12-24-269-semantic-end-to-end-acceptance.md)|feat/plan-history|Dot|已完成：真实联合人工4/5，日语源选择仍待优化|
|[2026-12-24 · Web 当前云端候选 #267](2026-12-24-267-component-web-current-cloud.md)|feat/plan-history|Dot 子代理|已完成：Win/WSL31/31，明确拒用旧无限账本和QQ额度|
|[2026-12-24 · 旧史只读审核 #264](2026-12-24-264-legacy-archive-review.md)|feat/plan-history|Dot 子代理|已完成：Win/WSL24/24，旧档独立保守审阅|
|[2026-12-24 · 多语种本机向量召回 #265](2026-12-24-265-component-multilingual-semantic.md)|feat/plan-history|Dot 子代理|已完成：Win/WSL7/7，增量与覆盖提示|
|[2026-12-24 · 本机真实多语义向量验收 #266](2026-12-24-266-real-embedding-acceptance.md)|feat/plan-history|Dot|已完成：CPU实测三正例Top1，候选需事实核验|
|[2026-12-24 · 分量跨端持久候选 #263](2026-12-24-263-component-synced-candidate.md)|feat/plan-history|Dot|已完成：Win/WSL同摘要及完整空槽通过|
|[2026-12-24 · 可抢占空闲离窗压缩 #261](2026-12-24-261-preemptible-idle-compression.md)|feat/plan-history|Dot 子代理|已完成：双平台37+36+1，先回复再空闲压缩|
|[2026-12-24 · 分量云有据许可候选 #262](2026-12-24-262-component-cloud-evidence.md)|feat/plan-history|Dot 子代理|已完成：Win66+1skip/WSL67/67，默认关且未外发|
|[2026-12-24 · 分量持久双端同步宿主 #260](2026-12-24-260-component-synced-host.md)|feat/plan-history|Dot 子代理|已完成：Win/WSL16/16，真实两合成进程|
|[2026-12-24 · 双端切换控制面 #258](2026-12-24-258-amf1-cutover-runbook.md)|feat/plan-history|Dot 子代理|已完成：Win/WSL22/22，停写前运行清单|
|[2026-12-24 · 分量真实离窗压缩 #253](2026-12-24-253-actual-departure-compression.md)|feat/plan-history|Dot 子代理|已完成：双平台专项39及20/20，合成五问5/5|
|[2026-12-24 · 终身记忆成品接入候选 #257](2026-12-24-257-component-product-integration.md)|feat/plan-history|Dot|已完成：r2双平台通过，整仓2042无失败|
|[2026-12-24 · 分量 QQ 自动媒体 #255](2026-12-24-255-component-qq-auto-media.md)|feat/plan-history|Dot 子代理|已完成：Win/WSL56/56，同轮自动媒体|
|[2026-12-24 · 正式双端只读预检 #256](2026-12-24-256-amf1-metadata-live-preflight.md)|feat/plan-history|Dot|已完成：PC40/ECS52事件，云未同步12，QQ计数正常|
|[2026-12-24 · 分量角色表现接线 #254](2026-12-24-254-component-avatar.md)|feat/plan-history|Dot 子代理|已完成：Win/WSL46/46，真实Edge空壳角色协议|
|[2026-12-24 · AMF1 离线转换入口 #252](2026-12-24-252-amf1-offline-conversion.md)|feat/plan-history|Dot 子代理|已完成：Win/WSL21/21，隔离冷备转换|
|[2026-12-24 · 持久 QQ 统一宿主 #249](2026-12-24-249-persistent-qq-host.md)|feat/plan-history|Dot 子代理|已完成：Win/WSL40/40，同库与假通信协议|
|[2026-12-24 · 分量记忆持久成品候选 #251](2026-12-24-251-component-persistent-candidate.md)|feat/plan-history|Dot|已完成：双平台冻结与持久恢复空槽通过|
|[2026-12-24 · 自然记忆唤回 #248](2026-12-24-248-natural-memory-recall.md)|feat/plan-history|Dot 子代理|已完成：Win/WSL25/25，实际HTTPS自然问日程|
|[2026-12-24 · 分量见证受控修复 #250](2026-12-24-250-component-witness-recovery.md)|feat/plan-history|Dot|已完成：Win/WSL3/3，精确已有撤回恢复|
|[2026-12-24 · 分量双端切换协调 #247](2026-12-24-247-component-cutover.md)|feat/plan-history|Dot 子代理|已完成：Win/WSL19/19，双进程栅栏与拒旧回退|
|[2026-12-24 · 分量日用感知接线 #246](2026-12-24-246-component-perception.md)|feat/plan-history|Dot 子代理|已完成：Win/WSL30/30，Edge草稿与确认单帧|
|[2026-12-24 · 分量日用维护后台 #242](2026-12-24-242-component-admin.md)|feat/plan-history|Dot 子代理|已完成：Win/WSL19/19，真实回环后台与人格|
|[2026-12-24 · 分量持久日用宿主 #245](2026-12-24-245-component-persistent-host.md)|feat/plan-history|Dot 子代理|已完成：Win/WSL7/7，实进程重启与见证|
|[2026-12-24 · 分量记忆日用候选 #244](2026-12-24-244-component-daily-candidate.md)|feat/plan-history|Dot|已完成：双平台同冻结，整仓旧回环单测复验4/4|
|[2026-12-24 · 分量日用容量门禁 #243](2026-12-24-243-component-capacity-gate.md)|feat/plan-history|Dot 子代理|已完成：Win/WSL78/78，原生容量/外发门禁|
|[2026-12-24 · 分量日用真实算力接线 #241](2026-12-24-241-component-daily-compute.md)|feat/plan-history|Dot 子代理|已完成：Win/WSL19/19与Edge，模拟本机算力及语音|
|[2026-12-24 · 分量日用语音与表现 #240](2026-12-24-240-component-speech.md)|feat/plan-history|Dot 子代理|已完成：Win/WSL 34/34，源绑定静音协议与打断|
|[2026-12-24 · 分量仅当前云端回退 #239](2026-12-24-239-component-current-cloud.md)|feat/plan-history|Dot 子代理|已完成：Win39+1跳过/WSL40，旧16次配额测试|
|[2026-12-24 · 新组件电脑算力桥 #238](2026-12-24-238-component-bridge-model.md)|feat/plan-history|Dot|已完成：Win/WSL4/4，云角色本机桥|
|[2026-12-24 · 分量独立撤回见证 #237](2026-12-24-237-component-external-witness.md)|feat/plan-history|Dot|已完成：双平台5/5，多文件回退拒读|
|[2026-12-24 · 语义候选上下文 #233](2026-12-24-233-semantic-context.md)|feat/plan-history|Dot 子代理|已完成：双平台48/48，受控候选与日期|
|[2026-12-24 · 长期容量预警 #234](2026-12-24-234-component-capacity.md)|feat/plan-history|Dot 子代理|已完成：Win/WSL5/5，长期容量与预留|
|[2026-12-24 · QQ普通组件会话 #235](2026-12-24-235-component-qq-dialogue.md)|feat/plan-history|Dot 子代理|已完成：Win66+1跳过/WSL67，真实协议假发送|
|[2026-12-24 · 真实本机记忆验收准备 #236](2026-12-24-236-real-local-memory-acceptance.md)|feat/plan-history|Dot|已完成：真实本机3/5，跨语言检索待优化|
|[2026-12-24 · 组件日用Web接入 #232](2026-12-24-232-component-daily-ui.md)|feat/plan-history|Dot 子代理|已完成：双平台5/5，独立双日用页面|
|[2026-12-24 · 组件主动QQ适配 #230](2026-12-24-230-component-qq-proactive.md)|feat/plan-history|Dot 子代理|已完成：Windows67+1跳过/WSL68，QQ候选不发送|
|[2026-12-24 · 本机语义检索融合 #229](2026-12-24-229-local-semantic-rag.md)|feat/plan-history|Dot 子代理|已完成：双平台42/42，语义仅候选|
|[2026-12-24 · 分量终身记忆与体验候选 #231](2026-12-24-231-component-memory-candidate.md)|feat/plan-history|Dot|已完成：冻结双平台通过，#232并行中间态失败已定向复验|
|[2026-12-24 · 本机自然对话有据压缩 #228](2026-12-24-228-component-extractive-summary.md)|feat/plan-history|Dot|已完成：双端8/8，实际离窗与完整句|
|[2026-12-24 · 本机终身记忆体验 #225](2026-12-24-225-memory-lab.md)|feat/plan-history|Dot 子代理|已完成：真实Edge 8项，双平台HTTPS|
|[2026-12-24 · 分量跨独立进程验收 #226](2026-12-24-226-component-cross-process.md)|feat/plan-history|Dot|已完成：Win/WSL独立进程冷重启与撤回|
|[2026-12-24 · 分量记忆和动态遗忘 #222](2026-12-24-222-component-lifetime.md)|feat/plan-history|Dot 子代理|已完成：两端30/30，动态遗忘与真实离窗|
|[2026-12-24 · 分量全库增量 RAG #223](2026-12-24-223-component-incremental-rag.md)|feat/plan-history|Dot 子代理|已完成：双端37/37，10万分量增量RAG|
|[2026-12-24 · 新分量 mTLS 同步 #224](2026-12-24-224-component-mtls.md)|feat/plan-history|Dot|已完成：双端4/4，实际回环mTLS|
|[2026-12-24 · 下一代分量迁移准备 #221](2026-12-24-221-component-migration-prepare.md)|feat/plan-history|Dot|已完成：双端6/6，原定与现定、旧原话受控导入|
|[2026-12-24 · 长时记忆回放 #220](2026-12-24-220-lifetime-replay.md)|feat/plan-history|Dot 子代理|已完成：双端36轮回放及9质量问题|
|[2026-12-24 · 自动认知投影 #219](2026-12-24-219-cognition-projection.md)|feat/plan-history|Dot 子代理|已完成：两端35/35，认知与权威来源|
|[2026-12-24 · 记忆证据统一预算 #218](2026-12-24-218-evidence-context.md)|feat/plan-history|Dot 子代理|已完成：两端43/43，真实组合与自动规划|
|[2026-12-24 · 分量来源持久事件 #217](2026-12-24-217-component-store.md)|feat/plan-history|Dot 子代理|已完成：双平台22/22，真SQLite万轮与撤回|
|[2026-12-24 · 终身记忆第一轮候选 #216](2026-12-24-216-memory-candidate.md)|feat/plan-history|Dot|已完成：Win/WSL同摘要空槽，整仓1742无失败|
|[2026-12-24 · 终身记忆开发恢复与压缩统筹 #215](2026-12-24-215-memory-resume.md)|feat/plan-history|Dot|已完成：#216冻结及后续四路|
|[2026-12-23 · 终身认知与自然淡忘 #214](2026-12-23-214-lifetime-cognition.md)|feat/plan-history|Dot 子代理|已完成：Windows/WSL 32/32，增量摘要与撤回|
|[2026-12-23 · AMF2 日用运行 #213](2026-12-23-213-amf2-runtime.md)|feat/plan-history|Dot 子代理|已完成：Windows/WSL 17/17，真实回环与105轮|
|[2026-12-23 · AMF2 全库增量索引 #212](2026-12-23-212-amf2-incremental-index.md)|feat/plan-history|Dot 子代理|已完成：Windows/WSL 42/42，十万干扰与撤回|
|[2026-12-23 · Token 短期记忆滑窗 #211](2026-12-23-211-short-memory-window.md)|feat/plan-history|Dot 子代理|已完成：Windows/WSL 73/73，本机动态窗口与权重门禁|
|[2026-12-23 · 终身记忆系统统筹 #210](2026-12-23-210-lifetime-memory-main.md)|feat/plan-history|Dot|已完成：#216冻结与后续开发|
|[2026-12-23 · QQ表情草稿发布审阅 #205](2026-12-23-205-sticker-publication-review.md)|feat/plan-history|Dot 子代理|已完成：双平台8/8|
|[2026-12-23 · 独立候选安全审查 #204](2026-12-23-204-candidate-security-review.md)|feat/plan-history|Dot 子代理|已完成：识别并发和会话门禁加固点|
|[2026-12-23 · AMF2正式双端切换门禁 #203](2026-12-23-203-amf2-cutover-plan.md)|feat/plan-history|Dot 子代理|已完成：只读预检及迁移批准方案|
|[2026-12-23 · AMF2全库候选检索索引 #202](2026-12-23-202-amf2-retrieval-index.md)|feat/plan-history|Dot 子代理|已完成：双平台18/18、十万合成压力|
|[2026-12-23 · 软件设置式后台候选 #209](2026-12-23-209-admin-settings-candidate.md)|feat/plan-history|Dot|已完成：双平台冻结验收，待本人视觉确认|
|[2026-12-23 · 软件设置式后台视觉改版 #208](2026-12-23-208-admin-settings-shell.md)|feat/plan-history|Dot 子代理|已完成：真实桌面与移动设置式视觉改版|
|[2026-12-23 · 后台权限加固与索引候选 #207](2026-12-23-207-admin-hardening-release.md)|feat/plan-history|Dot|已完成：双平台冻结空目录、定向41/41|
|[2026-12-23 · 长期索引与上线边界后续统筹 #206](2026-12-23-206-memory-index-hardening-main.md)|feat/plan-history|Dot|已完成：索引、AMF2迁移、安全与表情发布准备|
|[2026-12-23 · 独立后台与本机自主记忆候选 #201](2026-12-23-201-admin-candidate.md)|feat/plan-history|Dot|已完成：双平台冻结、1643整仓无失败|
|[2026-12-23 · 独立PC后台 #200](2026-12-23-200-pc-admin.md)|feat/plan-history|Dot 子代理|已完成：双平台17/17、独立PC Edge|
|[2026-12-23 · AMF2有据历史检索 #199](2026-12-23-199-amf2-memory-rag.md)|feat/plan-history|Dot 子代理|已完成：双平台33/33|
|[2026-12-23 · 本机自主记忆编排 #198](2026-12-23-198-memory-flow.md)|feat/plan-history|Dot 子代理|已完成：双平台30/30|
|[2026-12-23 · 本机桥记忆规划协议 #197](2026-12-23-197-local-memory-planner.md)|feat/plan-history|Dot 子代理|已完成：双平台48/48|
|[2026-12-23 · 私人表情草稿管理 #196](2026-12-23-196-admin-stickers.md)|feat/plan-history|Dot|已完成：合成实窗上传/预览、未修改现用|
|[2026-12-23 · 模型记忆工具与有据提议 #195](2026-12-23-195-model-memory-agent.md)|feat/plan-history|Dot 子代理|已完成：双平台15/15|
|[2026-12-23 · 本机有据 RAG #194](2026-12-23-194-memory-rag.md)|feat/plan-history|Dot 子代理|已完成：双平台15/15|
|[2026-12-23 · 节点人格版本及固定提示词 #193](2026-12-23-193-admin-persona.md)|feat/plan-history|Dot 子代理|已完成：Win8+1skip、WSL9/9|
|[2026-12-23 · 独立后台与普通记忆管理 #192](2026-12-23-192-admin-console.md)|feat/plan-history|Dot 子代理|已完成：双平台8/8|
|[2026-12-23 · 维护后台与长期认知统筹 #191](2026-12-23-191-admin-memory-main.md)|feat/plan-history|Dot|已完成：两批八路后台与长期记忆候选|
|[2026-12-23 · #189 QQ 每日额度正式更新 #190](2026-12-23-190-qq-budget-release.md)|feat/plan-history|Dot|已完成：#189 正式上线，两个日额度生效|
|[2026-12-23 · QQ 日额度独立集成审查 #188](2026-12-23-188-qq-cloud-audit.md)|feat/plan-history|Dot 子代理|已完成：双平台7/7|
|[2026-12-23 · QQ 固定云文字与主动判断路由 #187](2026-12-23-187-qq-cloud-route.md)|feat/plan-history|Dot 子代理|已完成：双平台11/11及相关回归|
|[2026-12-23 · QQ 云端共享日额度 #186](2026-12-23-186-qq-cloud-budget.md)|feat/plan-history|Dot 子代理|已完成：WSL13/13、Win12+1环境跳过|
|[2026-12-23 · QQ 主动策略日额度 #185](2026-12-23-185-qq-daily-policy.md)|feat/plan-history|Dot 子代理|已完成：Windows/WSL34/34|
|[2026-12-23 · QQ 自主行为与云端日额度统筹 #184](2026-12-23-184-qq-daily-budget-main.md)|feat/plan-history|Dot|已完成：#189 双平台冻结及整仓1561无失败|
|[2026-12-23 · QQ 常驻自主消息与个人跟进 #183](2026-12-23-183-qq-proactive-enable.md)|feat/plan-history|Dot|已完成：常驻主动与个人跟进授权、服务复核|
|[2026-12-23 · #181 日用 QQ 正式更新 #182](2026-12-23-182-qq-daily-release.md)|feat/plan-history|Dot|已完成：#181 正式上线与真实自动媒体验收|
|[2026-12-23 · QQ Bridge 一次媒体意图 #177](2026-12-23-177-qq-bridge-intent.md)|feat/plan-history|Dot 子代理|已完成：双平台各 38 项|
|[2026-12-23 · QQ 核心媒体侧车 #178](2026-12-23-178-qq-core-intent.md)|feat/plan-history|Dot 子代理|已完成：双平台各20/20|
|[2026-12-23 · QQ 私人表情包管理 #179](2026-12-23-179-qq-sticker-catalog.md)|feat/plan-history|Dot 子代理|已完成：Win15/15、WSL14+1可选Pillow跳过|
|[2026-12-23 · QQ 日用有据主动候选 #180](2026-12-23-180-qq-proactive-daily.md)|feat/plan-history|Dot 子代理|已完成：Windows/WSL28/28|
|[2026-12-23 · QQ 日用自主媒体与行为统筹 #176](2026-12-23-176-qq-daily-main.md)|feat/plan-history|Dot|已完成：#181 冻结双平台、1524回归无失败|
|[2026-12-23 · QQ 单次表情包实机 #175](2026-12-23-175-qq-sticker-field.md)|feat/plan-history|Dot|已完成：实际表情包上传/发送 200，本人收到|
|[2026-12-23 · QQ 单次主动消息实机 #174](2026-12-23-174-qq-proactive-field.md)|feat/plan-history|Dot|已完成：主动消息 HTTP 200，本人收到|
|[2026-12-23 · QQ 真实语音验收 #173](2026-12-23-173-qq-voice-field.md)|feat/plan-history|Dot|已完成：实际 QQ 语音上传/发送 200，本人收到|
|[2026-12-23 · QQ 正式文字通道 #172](2026-12-23-172-qq-production-release.md)|feat/plan-history|Dot|已完成：真实 QQ 文字收发及 Web 同库验收|
|[2026-12-23 · QQ ECS 隔离配对 #171](2026-12-23-171-qq-ecs-pair.md)|feat/plan-history|Dot|已完成：真实 QQ 本人配对，通讯默认关闭|
|[2026-12-23 · QQ 通讯渠道统筹 #165](2026-12-23-165-qq-channel-main.md)|feat/plan-history|Dot|已完成：#170 双平台冻结、1451回归无失败|
|[2026-12-23 · QQ 官方网关 #166](2026-12-23-166-qq-transport.md)|feat/plan-history|Dot 子代理|已完成：Win/WSL14/14与真WSS|
|[2026-12-23 · QQ 对话与统一记忆 #167](2026-12-23-167-qq-core.md)|feat/plan-history|Dot 子代理|已完成：Win11/11、WSL28含回归|
|[2026-12-23 · QQ 语音及表情包 #168](2026-12-23-168-qq-media.md)|feat/plan-history|Dot 子代理|已完成：双平台17项、Linux真实SILK|
|[2026-12-23 · QQ 自主行为 #169](2026-12-23-169-qq-proactive.md)|feat/plan-history|Dot 子代理|已完成：新增17/17双平台、PC自主判断|
|[2026-12-23 · 清理过时构建产物 #164](2026-12-23-164-build-cleanup.md)|feat/plan-history|Dot|已完成：逻辑清理43.43 GiB，实际释放28.69 GiB|
|[2026-12-23 · 独立电脑口令持久化 #163](2026-12-23-163-pc-password-persistence.md)|feat/plan-history|Dot|已完成：Windows DPAPI 4/4、实际入口检查|
|[2026-12-23 · 共享 Web 成品候选 #162](2026-12-23-162-shared-product-candidate.md)|feat/plan-history|Dot|已完成：#162/r2 双平台、整仓、真实 PC 切换|
|[2026-12-23 · 统一前端统筹](2026-12-23-157-shared-web-main.md)|feat/plan-history|Dot|已完成：四路、#162/r2 正式 PC 代码切换|
|[2026-12-23 · 独立电脑共享 Web 外壳](2026-12-23-158-pc-shared-shell.md)|feat/plan-history|Dot 子代理|已完成：Win/WSL24/24、跨槽#149兼容|
|[2026-12-23 · 独立电脑共享 Web 业务控制](2026-12-23-159-pc-shared-controls.md)|feat/plan-history|Dot 子代理|已完成：Node7/7，视觉登录差修复|
|[2026-12-23 · 独立电脑共享 Web 媒体](2026-12-23-160-pc-shared-media.md)|feat/plan-history|Dot 子代理|已完成：Node18/18、r2 清缓存复验|
|[2026-12-23 · 共享 Web 跨端视觉验收](2026-12-23-161-pc-shared-validation.md)|feat/plan-history|Dot 子代理|已完成：20图、66项0px、真角色与缓存|
|[2026-12-23 · #149 正式 AMF1 配对](2026-12-23-156-production-amf1-pair.md)|feat/plan-history|Dot|已完成：正式双库配对、普通历史同步、日程读写删除实机通过|
|[2026-12-23 · Windows/ECS 独立 AMF1 合成跨机验收](2026-12-23-155-ssh-cross-host-replica.md)|feat/plan-history|Dot|已完成：真实 Windows/ECS mTLS、SSH断链合并、双方冷重开|
|[2026-12-23 · #149 公网电脑算力与独立 PC](2026-12-23-154-pc-local-field.md)|feat/plan-history|Dot、用户|已完成：公网 PC LLM/TTS，独立网页本地对话/朗读/日程/今日变更|
|[2026-12-23 · #149 实体手机云端对话与语音](2026-12-23-153-real-cloud-voice.md)|feat/plan-history|Dot、用户|已完成：移动网云端文字、语音、角色，非声学计时|
|[2026-12-23 · #149 公网实体双端日程验收](2026-12-23-152-real-cross-device-agenda.md)|feat/plan-history|Dot、用户|已完成：移动网络日程双向及 Bridge 离线，未整机断电|
|[2026-12-23 · ECS 正式切换 #149](2026-12-23-151-ecs-product149-release.md)|feat/plan-history|Dot|已完成：实际冷备、回退与 #149 上线，公网验证|
|[2026-12-23 · #149 ECS SSH 隔离验收](2026-12-23-150-ecs-ssh-pilot.md)|feat/plan-history|Dot|已完成：真 ECS 回环与实际 #114 代码合成升退，线上未变|
|[2026-12-23 · 第五轮独立成品候选](2026-12-23-149-product-candidate.md)|feat/plan-history|Dot|已完成：Win/WSL 同摘要、空槽业务和合成媒体验证|
|[2026-12-23 · 独立电脑主动跟进](2026-12-23-148-pc-proactive-followup.md)|feat/plan-history|Dot 子代理|已完成：Win21+1跳过/WSL22、真Edge同库跟进|
|[2026-12-23 · 日用 Web 主动视频文件取帧](2026-12-23-147-web-video-file-frame.md)|feat/plan-history|Dot 子代理|已完成：Node14/14、真Edge MP4单帧及旧感知回归|
|[2026-12-23 · 独立电脑语音通话打断](2026-12-23-146-pc-voice-interrupt.md)|feat/plan-history|Dot 子代理|已完成：真实Edge合成声画/虚拟麦，Node5/5|
|[2026-12-23 · 普通记忆 AMF2 安全迁移演练](2026-12-23-145-amf2-migration-rehearsal.md)|feat/plan-history|Dot 子代理|已完成：Win/WSL13/13，隔离停写迁移及外部水位|
|[2026-12-23 · 成品化迁移与实时感知统筹](2026-12-23-144-product-readiness-next.md)|feat/plan-history|Dot|已完成：1373整仓无失败（60环境跳过），#149双平台冻结|
|[2026-12-23 · 日用主动跟进列表时序复核](2026-12-23-143-proactive-list-race.md)|feat/plan-history|Dot 子代理|已完成：真实乱序复现与新旧栈修复，专项4/4|
|[2026-12-23 · 第四轮独立成品候选](2026-12-23-142-product-candidate.md)|feat/plan-history|Dot|已完成：初版与 r2 独立冻结，Win/WSL 同摘要及 AMF2 版本屏障|
|[2026-12-23 · 日用 Web 手动图片文件](2026-12-23-141-web-image-file.md)|feat/plan-history|Dot 子代理|已完成：Node12/12，真实 Edge 选图/相机/屏幕|
|[2026-12-23 · 普通对话撤回协议](2026-12-23-140-chat-withdrawal-contract.md)|feat/plan-history|Dot 子代理|已完成：Win/WSL26/26，隔离 AMF2，新旧拒开；未迁移|
|[2026-12-23 · 电脑独立连续语音](2026-12-23-139-pc-continuous-voice.md)|feat/plan-history|Dot 子代理|已完成：真 Edge 段间10/13ms，Node8/8|
|[2026-12-23 · 电脑独立局域网准入](2026-12-23-138-pc-lan-admission.md)|feat/plan-history|Dot 子代理|已完成：Win/WSL26/26，模拟 LAN 精确准入|
|[2026-12-23 · 成品化第四轮统筹](2026-12-23-137-product-use-continuation.md)|feat/plan-history|Dot|已完成：#142/r2 双平台、真Edge双栈，整仓1359初次1旧包断言修复后专项17/17|
|[2026-12-23 · 电脑独立成品候选](2026-12-23-136-pc-product-candidate.md)|feat/plan-history|Dot|已完成：Win/WSL 同摘要与空目录独立验收，121 文件|
|[2026-12-23 · 日用 Web 主动屏幕感知](2026-12-23-135-web-screen-share.md)|feat/plan-history|Dot 子代理|已完成：真 Edge 单张屏幕与原摄像头，Node8/8、作用域8/8|
|[2026-12-23 · 电脑本地语音输入](2026-12-23-134-pc-local-asr.md)|feat/plan-history|Dot 子代理|已完成：Win/WSL8/8、Node3/3、真 Edge 音调草稿|
|[2026-12-23 · 电脑独立 Live2D 与语音界面](2026-12-23-133-pc-live2d-stage.md)|feat/plan-history|Dot 子代理|已完成：真 Edge 独立 PC/私有角色/合成 PCM、Node4/4|
|[2026-12-23 · 电脑本地分段语音](2026-12-23-132-pc-local-voice.md)|feat/plan-history|Dot 子代理|已完成：Win/WSL18/18，真实回环 HTTPS 与合成本地引擎|
|[2026-12-23 · 电脑独立成品化统筹](2026-12-23-131-pc-offline-product.md)|feat/plan-history|Dot|已完成：1340 项整仓（60 跳过），四路、#136 双平台冻结|
|[2026-12-23 · 独立代码槽升级回退演练](2026-12-23-130-offline-code-slot-rehearsal.md)|feat/plan-history|Dot 子代理|已完成：非 root Linux 四次独立 HTTPS，升级/回退同库持久、撤回和注销不复活|
|[2026-12-23 · 成品化第二轮独立候选](2026-12-23-129-product-candidate.md)|feat/plan-history|Dot 子代理|已完成：Win/WSL11/11，新包独立重建逐字节一致、空目录实际入口|
|[2026-12-23 · 日用Web视觉连续感知](2026-12-23-128-live-visual-continuity.md)|feat/plan-history|Dot 子代理|已完成：Node7/7、WSL20/20、真Edge对照和私密单张|
|[2026-12-23 · 日用Web自主反思与认知](2026-12-23-127-live-reflection-cognition.md)|feat/plan-history|Dot 子代理|已完成：Win/WSL24/24，真实 HTTPS 原文/草稿/轻量复核撤回|
|[2026-12-23 · 日用Web连续语音](2026-12-23-126-live-continuous-speech.md)|feat/plan-history|Dot 子代理|已完成：前端6/6、真Edge段间18/16ms、TLS撤权1/1|
|[2026-12-23 · 电脑副本独立离线对话](2026-12-23-125-pc-offline-dialogue.md)|feat/plan-history|Dot 子代理|已完成：Win/WSL12/12，真实回环 HTTPS、Ollama替身及同步|
|[2026-12-23 · 成品化第二轮统筹](2026-12-23-124-product-core-continuation.md)|feat/plan-history|Dot|已完成：#125–130 四路与回退、双栈真Edge、冻结候选、整仓三项时序夹具8/8定向复验|
|[2026-12-23 · 日用 Web 离线更新包](2026-12-23-123-live-update-bundle.md)|feat/plan-history|Dot 子代理|已完成：Win/WSL7/7，r2 逐字节一致及空目录 HTTPS 验收|
|[2026-12-23 · 预览库独立目录保护](2026-12-23-122-preview-state-ownership.md)|feat/plan-history|Dot 子代理|已完成：Win9通过1跳过，WSL10/10|
|[2026-12-23 · 日用 Live2D 表情动作完整接入](2026-12-23-121-live-stage-motion.md)|feat/plan-history|Dot 子代理|已完成：Node4/4、真 Core 10表情15动作|
|[2026-12-23 · 日用 Web 生成来源冻结](2026-12-23-120-live-frozen-generation-context.md)|feat/plan-history|Dot 子代理|已完成：Win/WSL26/26，生成中改期撤回拒写|
|[2026-12-23 · 日用 Web 故障恢复](2026-12-23-119-web-recovery.md)|feat/plan-history|Dot 子代理|已完成：WSL23/23（组合），停机加密恢复与会话失效|
|[2026-12-23 · 日用 Web 长期记忆完善](2026-12-23-118-web-memory-enrichment.md)|feat/plan-history|Dot 子代理|已完成：Win/WSL11/11 含真实 HTTPS 分页与撤回|
|[2026-12-23 · 日用 Web 主动行为](2026-12-23-117-web-proactive.md)|feat/plan-history|Dot 子代理|已完成：Win 12 通过 1 跳过、WSL 13/13；真实回环 TLS 双会话|
|[2026-12-23 · 日用 Web 跨端数据同步](2026-12-23-116-web-real-replication.md)|feat/plan-history|Dot 子代理|已完成：Win/WSL21/21，独立浏览器和 mTLS 回环|
|[2026-12-23 · 四路核心系统统筹与集成](2026-12-23-115-parallel-core-coordination.md)|feat/plan-history|Dot|已完成：#116–123 集成、真实 Edge 双栈、跨平台验证及 r2 候选；整仓跨日夹具问题修复并29/29复验|
|[2026-12-23 · 浏览器密码管理器自动填充与 30 天哈希持久化会话](2026-12-23-114-autofill-persistent-sessions.md)|feat/plan-history|Antigravity|已完成：已热更 ECS 并重启，Win/WSL 28/28、Edge 双栈与公网严格 TLS 全通|
|[2026-12-23 · Live2D 深空星空背景修复、多模态视频通话、齿轮图标与自定义组合下拉菜单](2026-12-23-113-starfield-video-call-gear-combobox.md)|feat/plan-history|Antigravity|已完成：已热更 ECS 双服务，严格 TLS 与 401/403/421 全通|
|[2026-12-22 · ECS 热更部署 #110/#111 与 pc-bridge.token 配置](2026-12-22-112-ecs-hotupdate-110-111-pc-bridge.md)|feat/plan-history|Antigravity|已完成：ECS双服务active，严格TLS与401/403/421/pc-bridge全通|
|[2026-12-22 · 星空背景、语音识别、自定义多厂商模型、电脑端本地桥接、极简圆形 UI、自动朗读与 Live2D 缓存/布局优化](2026-12-22-111-starfield-asr-custom-pc-models-ui.md)|feat/plan-history|Antigravity|已完成：8项全部落地，Edge双栈+Win/WSL 23/23+全仓1220项通过|
|[2026-12-22 · 日用 Web 多轮记忆、私密会话、表情联动与次代模型双栈本地升级](2026-12-22-110-live-memory-private-successor.md)|feat/plan-history|Antigravity|已完成：Edge双栈+Live2D通过，Win/WSL专项18/18，全仓1215项通过|
|[2026-12-22 · 私用 ECS 登录后自动托管 Live2D 角色包](2026-12-22-109-server-hosted-private-avatar.md)|feat/plan-history|Antigravity|已完成：role.av86 私有托管上线，Win/WSL 11/11(skip)及 401 鉴权验通|
|[2026-12-22 · Neo-Amadeus 全屏 Live2D 未来科幻前端重做与上线](2026-12-22-108-neo-amadeus-live-ui.md)|feat/plan-history|Antigravity|已完成：全新 clients/live_ui/ 已上线 ECS 18443 并验通公网
|[2026-12-22 · 取消本地次数门禁与软账本锁死](2026-12-22-107-remove-local-count-gate.md)|feat/plan-history|Antigravity|已完成：上线 web_daily_live.py，WSL 2/2、Win 10/10(skip 4)及公网验通|
|[2026-12-22 · ECS #85/#88 百炼栈与 18443 Nginx IP HTTPS 部署](2026-12-22-106-ecs-daily85-ip-deploy.md)|feat/plan-history|Antigravity|已完成：ECS 上线 18443 HTTPS + 5元软预算，公网 200/401/421 实测通过|
|[2026-12-22 · 备案前公网 IP 高位端口 HTTPS 边缘与 #85/#88 部署准备](2026-12-22-105-ip-edge-ecs-deployment-prep.md)|feat/plan-history|Antigravity|已完成：ADR 0026、ip_edge.py、ECS-IP 手册，Win/WSL 8/8(skip 3)|
|[2026-12-22 · 次代日用统一流程跑通与候选包锁定](2026-12-22-104-daily99-e2e-flow.md)|feat/plan-history|Antigravity|已完成：修 stop 404、锁 #99 包、Win/WSL 复验及全仓 1201 项通过|
|[2026-12-22 · 新语音与整轮朗读接入](2026-12-22-101-successor-current-reading.md)|feat/plan-history|Dot 子代理|已完成：单段/整轮真实替身与AMS2（正文已标完成）|
|[2026-12-22 · 新版同窗角色独立复验](2026-12-22-102-daily99-browser-acceptance.md)|feat/plan-history|Dot 子代理|待收口（主体已由 #104 修复并复验通过）：真实隔离 Edge 与本机角色|
|[2026-12-22 · 交接序号扩展](2026-12-22-103-handoff-sequence.md)|feat/plan-history|Dot|已完成：序号自然超过99，不改其他门禁|
|[2026-12-22 · 新账本恢复边界审查](2026-12-22-100-successor-restore-review.md)|feat/plan-history|Dot 子代理|待收口（独立空目录复验已由 #104 完成）：独立锚与五库核查|
|[2026-12-22 · 下一代日用唯一候选](2026-12-22-99-successor-daily-candidate.md)|feat/plan-history|Dot 子代理|待收口（候选包锁定与复验已由 #104 完成）：同页面与冻结打包|
|[2026-12-22 · 新文字计量接入](2026-12-22-98-successor-text-admission.md)|feat/plan-history|Dot 子代理|已完成：新文字同页及用量，Win/WSL23/23|
|[2026-12-22 · 替代模型共享预算账本](2026-12-22-97-successor-budget.md)|feat/plan-history|Dot 子代理|已完成：新库/旧库原子结转，双平台13/13|
|[2026-12-22 · 新 TTS 回环适配](2026-12-22-96-successor-voice-loopback.md)|feat/plan-history|Dot 子代理|已完成：真实回环TLS、共享账本，双平台27/27|
|[2026-12-22 · 本轮连贯朗读实现](2026-12-22-95-turn-reading.md)|feat/plan-history|Dot 子代理|已完成：真 Edge 连贯朗读/取消，WSL13/13|
|[2026-12-22 · 替代模型计费迁移](2026-12-22-94-successor-token-pricing.md)|feat/plan-history|Dot 子代理|已完成：新原价与 token 计量，双平台6/6|
|[2026-12-22 · 新 TTS 独立适配](2026-12-22-93-qwen-audio31-fixture.md)|feat/plan-history|Dot 子代理|已完成：新版SSE与token计量，双平台19/19|
|[2026-12-22 · 新文字模型独立适配](2026-12-22-92-qwen38-text-compat.md)|feat/plan-history|Dot 子代理|已完成：新版文字TLS与计量，双平台11/11|
|[2026-12-22 · 本轮连贯朗读方案](2026-12-22-91-turn-playback-plan.md)|feat/plan-history|Dot 子代理|已完成：独立队列7/7，不改日用页面|
|[2026-12-22 · 云端日语音色选型](2026-12-22-90-voice-choice.md)|feat/plan-history|Dot 子代理|已完成：官方音色/许可与替代模型研究|
|[2026-12-22 · 语音同次真实计量门禁](2026-12-22-89-metered-speech.md)|feat/plan-history|Dot 子代理|已完成：同次 SSE 末帧计量，Windows25/WSL23|
|[2026-12-22 · 日用费用账本检查点](2026-12-22-88-daily-cost-floor.md)|feat/plan-history|Dot 子代理|已完成：五库停机备份/拒绝旧状态，WSL5/5|
|[2026-12-22 · 实际日用软预算与核账](2026-12-22-87-daily-soft-budget.md)|feat/plan-history|Dot 子代理|已完成：1/5/10 元软预算离线方案，双平台10/10|
|[2026-12-22 · 日用页面本地 Live2D](2026-12-22-86-daily-local-avatar.md)|feat/plan-history|Dot 子代理|已完成：本机33件指纹、真 Edge 口型与断线复用|
|[2026-12-22 · 日用提供商配置](2026-12-22-85-daily-provider-profile.md)|feat/plan-history|Dot 子代理|已完成：同部署候选、WSL7/7，未上云|
|[2026-12-22 · 日用语音接入](2026-12-22-84-daily-speech-gate.md)|feat/plan-history|Dot 子代理|已完成：真实适配器离线替身 + Edge，WSL 19/19|
|[2026-12-22 · 百炼语音修复槽单次真实复验](2026-12-22-83-dashscope-tts-shape-live.md)|feat/plan-history|Dot|已完成：真实 TTS 1.305s，126742 PCM 帧|
|[2026-12-22 · API 保守费用预留](2026-12-22-82-offline-cost-reservation.md)|feat/plan-history|Dot 子代理|已完成：固定值保守预留、Windows/WSL 各 7/7|
|[2026-12-22 · systemd 私有凭据 ACL 兼容](2026-12-22-81-systemd-private-credential-acl.md)|feat/plan-history|Dot 子代理|已完成：真实 WSL systemd、5/5；现场新槽通过|
|[2026-12-22 · ECS79 日用候选真实主机回环验收](2026-12-22-80-ecs79-live-rehearsal.md)|feat/plan-history|Dot|已完成：真机模拟朗读、持久计次、备份及重启；停止|
|[2026-12-22 · 云端日用服务发布候选](2026-12-22-79-daily-service-candidate.md)|feat/plan-history|Dot 子代理|已完成：同部署候选、WSL 3/3、未上云|
|[2026-12-22 · 仅离线 TTS 诊断探针](2026-12-22-78-dashscope-tts-shape-probe.md)|feat/plan-history|Dot 子代理|已完成：新旧包同帧验证，WSL 16/16；未上传|
|[2026-12-22 · 逐段当前答复语音授权](2026-12-22-76-current-speech-consent.md)|feat/plan-history|Dot 子代理|已完成：逐段确认、真 Edge 与 WSL 7/7；不启用真实语音|
|[2026-12-22 · 统一网页窄屏导航](2026-12-22-77-studio-mobile-navigation.md)|feat/plan-history|Dot 子代理|已完成：真实窄屏 Edge 快捷定位及 4 项回归|
|[2026-12-22 · 百炼 SSE 官方样本与形态修复](2026-12-22-75-dashscope-sse-shapes.md)|feat/plan-history|Dot 子代理|已完成：官方三帧复现并修复；WSL 29/29|
|[2026-12-22 · 百炼语音单次真实复验](2026-12-22-74-dashscope-tts-live-recheck.md)|feat/plan-history|Dot|已完成：单次复验 HTTP200，LOCAL_SSE_SHAPE；不再请求|
|[2026-12-22 · 真实文字服务安全配置门禁](2026-12-22-73-provider-service-gate.md)|feat/plan-history|Dot 子代理|已完成：独立回环配置、同意门禁和持久计次|
|[2026-12-22 · 仅语音单次复验候选](2026-12-22-72-dashscope-tts-only-probe.md)|feat/plan-history|Dot 子代理|已完成：单次便携语音复验包，WSL10/10|
|[2026-12-22 · 百炼语音首验解析诊断](2026-12-22-71-dashscope-tts-diagnosis.md)|feat/plan-history|Dot 子代理|已完成：复现三类官方合法SSE，Windows 25通过/WSL27通过|
|[2026-12-22 · 百炼专用 Key 与费用准备](2026-12-22-70-bailian-console-preparation.md)|feat/plan-history|Dot|已完成：文字成功；语音供应商200但客户端失败，转诊断|
|[2026-12-22 · 百炼文字/语音单次首验](2026-12-22-69-dashscope-first-probe.md)|feat/plan-history|Dot 子代理|已完成：单次合成探针及凭据门禁，WSL 8/8|
|[2026-12-22 · 统一网页语音输入](2026-12-22-68-unified-experience-mic.md)|feat/plan-history|Dot 子代理|已完成：真实同场14项与4项回归|
|[2026-12-22 · 统一网页角色模块](2026-12-22-67-local-experience-avatar.md)|feat/plan-history|Dot 子代理|已完成：真实 Edge Core 角色与撤权|
|[2026-12-22 · 统一网页体验](2026-12-22-66-browser-studio.md)|feat/plan-history|Dot 子代理|已完成：统一网页同场闭环与双平台专项|
|[2026-12-22 · 云语音截止边界复验](2026-12-22-65-cloud-tts-timeout.md)|feat/plan-history|Dot 子代理|已完成：测试时序修复，双平台17/17|
|[2026-12-22 · 云文字截止边界复验](2026-12-22-64-cloud-text-deadline-test.md)|feat/plan-history|Dot 子代理|已完成：测试时序修复，双平台18/18|
|[2026-12-22 · ECS60 统一云节点真机演练](2026-12-22-63-ecs60-live-rehearsal.md)|feat/plan-history|Dot|已完成：独立 ECS TLS、复启、持久计次与最新备份|
|[2026-12-22 · Web 麦克风草稿](2026-12-22-62-web-mic-draft.md)|feat/plan-history|Dot 子代理|已完成：虚拟设备真实录音、SenseVoice 本机转写|
|[2026-12-22 · 登录后本机 Live2D 试验](2026-12-22-61-loopback-avatar-viewer.md)|feat/plan-history|Dot 子代理|已完成：真实 Edge 角色、口型、表情与撤权|
|[2026-12-22 · 统一 ECS 常驻服务候选](2026-12-22-60-unified-ecs-service.md)|feat/plan-history|Dot 子代理|已完成：WSL 3/3，固定运维包及代码回滚|
|[2026-12-22 · Live2D 私人素材投放预检](2026-12-22-59-avatar-delivery-preflight.md)|feat/plan-history|Dot 子代理|已完成：30件本机素材摘要、Windows 6通过1跳过/WSL 7通过|
|[2026-12-22 · 百炼文字模型配置](2026-12-22-58-dashscope-text-profile.md)|feat/plan-history|Dot 子代理|已完成：百炼 Flash/Plus 双语候选、角色模型暂不启用|
|[2026-12-22 · 浏览器来源核对](2026-12-22-57-web-memory-browser.md)|feat/plan-history|Dot 子代理|已完成：本机可见来源核对、断网及撤回清屏|
|[2026-12-22 · 统一候选打包](2026-12-22-56-unified-package.md)|feat/plan-history|Dot 子代理|已完成：统一运行包及便携验收包，Win/WSL 各12项|
|[2026-12-22 · Web 可信记忆上下文](2026-12-22-55-web-memory-context.md)|feat/plan-history|Dot 子代理|已完成：本机检索、来源与撤回，Windows/WSL 各 6 项|
|[2026-12-22 · 云模型持久请求限额](2026-12-22-54-cloud-request-budget.md)|feat/plan-history|Dot 子代理|已完成：同机跨进程限制、Windows/WSL 各 9 项|
|[2026-12-22 · 浏览器可见对话查找](2026-12-22-53-browser-conversation-find.md)|feat/plan-history|Dot 子代理|已完成：真实 Edge 原文查找、窄屏与旧入口回归|
|[2026-12-22 · 日语 TTS 供应商预检](2026-12-22-52-dashscope-tts-preflight.md)|feat/plan-history|Dot 子代理|已完成：百炼日语 TTS 协议、16 项专项测试|
|[2026-12-22 · 公网 HTTPS 边缘安全门禁](2026-12-22-51-https-edge-gate.md)|feat/plan-history|Dot 子代理|已完成：真实 Nginx 双 TLS 回环及授权门禁|
|[2026-12-22 · 统一 Web 浏览器业务](2026-12-22-50-unified-web.md)|feat/plan-history|Dot 子代理|已完成：同库、语音接续和持久预算；Win 28 / WSL 4|
|[2026-12-22 · 公网 HTTPS 上线前开发统筹](2026-12-22-49-public-web-coordination.md)|feat/plan-history|Dot|已完成：统一候选、HTTPS、预算、记忆、语音与角色|
|[2026-12-22 · 独立 ECS 常驻服务实测](2026-12-22-48-ecs-service-live-rehearsal.md)|feat/plan-history|Dot|已完成：真实非 root 服务启动、重启、停机备份|
|[2026-12-22 · 私域浏览器业务链](2026-12-22-47-private-browser-chain.md)|feat/plan-history|Dot 子代理|同库浏览器操作、双节点 mTLS 与撤回|
|[2026-12-22 · 独立云私域接入方案](2026-12-22-46-private-access-plan.md)|feat/plan-history|Dot 子代理|只读方案与授权边界|
|[2026-12-22 · 独立 ECS 常驻服务演练](2026-12-22-45-ecs-service-rehearsal.md)|feat/plan-history|Dot 子代理|受限服务、备份与回滚|
|[2026-12-22 · 云端 TTS API 适配器](2026-12-22-44-cloud-tts-api.md)|feat/plan-history|Dot 子代理|显式配置、限次与合成验证|
|[2026-12-22 · 云端文字 API 适配器](2026-12-22-43-cloud-text-api.md)|feat/plan-history|Dot 子代理|显式配置、限次与合成验证|
|[2026-12-22 · 独立 ECS 运维与 API 接入准备](2026-12-22-42-ecs-api-coordination.md)|feat/plan-history|Dot|真实 systemd 回环与四路 API/运维准备|
|[2026-12-22 · 独立 ECS 合成回环首验](2026-12-22-41-ecs-loopback.md)|feat/plan-history|Dot|已完成：独立云主机合成回环与复启持久化|
|[2026-12-22 · 私域连接联测](2026-12-22-40-private-pair-validation.md)|feat/plan-history|Dot 子代理|合成双节点、撤回与授权分离|
|[2026-12-22 · 私域主机只读预检](2026-12-22-39-private-host-preflight.md)|feat/plan-history|Dot 子代理|候选包、证书和回环边界|
|[2026-12-22 · 节点双向 TLS](2026-12-22-37-private-tls.md)|feat/plan-history|Dot 子代理|成对证书及回环认证|
|[2026-12-22 · 隔离私域节点同步配对](2026-12-22-38-private-replica-pair.md)|feat/plan-history|Dot 子代理|已完成：合成库双进程同步与回环隔离|
|[2026-12-22 · 私域连接本机预验](2026-12-22-36-private-pair-coordination.md)|feat/plan-history|Dot|已完成：双向 TLS、同步与同机回环验收|
|[2026-12-22 · 手机同 Wi-Fi HTTPS 实机](2026-12-22-35-phone-wifi-https.md)|feat/plan-history|Dot|已完成：手机登录、改期与复启保留|
|[2026-12-22 · 独立主机候选打包](2026-12-22-31-web-host-package.md)|feat/plan-history|Dot 子代理|可复现白名单 ZIP 与 WSL 预验|
|[2026-12-22 · 独立主机 Web 候选运行入口](2026-12-22-32-web-host-runtime.md)|feat/plan-history|Dot 子代理|已完成：独立回环 TLS、浏览器白名单、合成流程|
|[2026-12-22 · 独立主机候选空目录验收](2026-12-22-34-web-host-integration.md)|feat/plan-history|Dot 子代理|已完成：同一候选包 Windows 与同机 WSL 空目录验证|
|[2026-12-22 · Web 双文件恢复门禁](2026-12-22-33-web-restore-gate.md)|feat/plan-history|Dot 子代理|已完成：独立检查点拒绝主库侧车同回滚|
|[2026-12-22 · 第五阶段独立主机预验](2026-12-22-30-web-host-coordination.md)|feat/plan-history|Dot|已完成：候选包与同机预验；实体待验|
|[2026-12-22 · 真实 Gemma 与 F1 网页试播](2026-12-22-29-real-web-voice.md)|feat/plan-history|Dot|已完成：本机真实 Gemma/F1、字幕口型与 Esc|
|[2026-12-22 · 浏览器接续状态机](2026-12-22-25-web-handoff-state.md)|feat/plan-history|Dot 子代理|停播许可、确认水位与领取|
|[2026-12-22 · W7 接续与实机准备](2026-12-22-28-web-handoff-integration.md)|feat/plan-history|Dot 子代理|已完成：双会话接续门禁、第五阶段验收准备|
|[2026-12-22 · Web 语音接续 API](2026-12-22-26-web-handoff-http.md)|feat/plan-history|Dot 子代理|已完成：停播确认与连续水位|
|[2026-12-22 · 浏览器显式接续与双会话验证](2026-12-22-27-web-handoff-ui.md)|feat/plan-history|Dot 子代理|已完成：两个独立 Edge 会话、停播回执、连贯接续|
|[2026-12-22 · 浏览器同节点接续预验](2026-12-22-24-web-handoff-coordination.md)|feat/plan-history|Dot|已完成：同节点接续本机预验|
|[2026-12-22 · 浏览器逐段语音合成](2026-12-22-20-web-voice-synth.md)|feat/plan-history|Dot 子代理|已完成：双语句组、F1 与有界音频|
|[2026-12-22 · Web 双端语音验收](2026-12-22-23-web-voice-integration.md)|feat/plan-history|Dot 子代理|已完成：电脑选模与云语音、分段、取消、独立 PC|
|[2026-12-22 · 浏览器语音字幕与可选角色](2026-12-22-22-web-voice-ui.md)|feat/plan-history|Dot 子代理|已完成：真实浏览器排空、字幕、硬停止与同源口型|
|[2026-12-22 · Web 语音播放服务](2026-12-22-21-web-voice-service.md)|feat/plan-history|Dot 子代理|已完成：当前可见答复、独占播放票和分段确认|
|[2026-12-22 · 第四阶段浏览器语音与角色](2026-12-22-19-web-voice-coordination.md)|feat/plan-history|Dot|已完成：分段合成、播放票与隔离 Live2D|
|[2026-12-22 · 电脑模型与出站工作线程](2026-12-22-15-pc-compute.md)|feat/plan-history|Dot 子代理|注册、心跳、调度和本机 Ollama 适配|
|[2026-12-22 · 电脑独立 HTTPS 服务](2026-12-22-17-pc-lan.md)|feat/plan-history|Dot 子代理|已完成：独立 HTTPS、断云模型与副本重连验证|
|[2026-12-22 · 浏览器电脑算力控制与验收](2026-12-22-18-pc-compute-ui.md)|feat/plan-history|Dot 子代理|已完成：浏览器显式选择、取消、断线与独立电脑文字验收|
|[2026-12-22 · Web 算力路由与事务](2026-12-22-16-web-compute-routing.md)|feat/plan-history|Dot 子代理|已完成：显式模型、完成回执与连接节点写入|
|[2026-12-22 · 第三阶段电脑算力与独立服务](2026-12-22-14-pc-compute-coordination.md)|feat/plan-history|Dot|已完成：第三阶段 W2/W4 文字本机预验|
|[2026-12-22 · W5–W6 双节点事件存储与合并](2026-12-22-10-replica-store.md)|feat/plan-history|Dot 子代理|已完成：持久事件、冲突、删除与重建|
|[2026-12-22 · 双节点回环传输与服务](2026-12-22-11-replica-service.md)|feat/plan-history|Dot 子代理|节点认证、出站传输和持久回执|
|[2026-12-22 · W5–W6 双节点浏览器](2026-12-22-12-replica-ui.md)|feat/plan-history|Dot 子代理|已完成：双节点界面、冲突和撤权浏览器验收|
|[2026-12-22 · W5–W6 双进程验收与恢复指南](2026-12-22-13-replica-integration.md)|feat/plan-history|Dot 子代理|合成双节点验收、使用与恢复边界|
|[2026-12-22 · 云与电脑离线同步](2026-12-22-09-sync-coordination.md)|feat/plan-history|Codex|已完成：双节点统筹与验收|
|[2026-12-22 · W1 回环集成与使用文档](2026-12-22-08-web-integration.md)|feat/plan-history|Dot 子代理|双会话集成与运行说明|
|[2026-12-22 · W1 浏览器终端前端](2026-12-22-07-web-ui.md)|feat/plan-history|Dot 子代理|已完成：本机响应式界面与真实浏览器验收|
|[2026-12-22 · W1 离线数据与对话](2026-12-22-06-web-store.md)|feat/plan-history|Dot 子代理|W1 持久化与模拟问答|
|[2026-12-22 · W1 本机 HTTP 服务与登录](2026-12-22-05-web-server.md)|feat/plan-history|Dot 子代理|已完成：回环服务与会话边界|
|[2026-12-22 · Web 开发统筹与验收](2026-12-22-04-web-coordination.md)|feat/plan-history|Codex|已完成：Web 前后端与 W1 本机预览验收|
|[2026-12-21 · Field83 专用模拟器就绪门禁与软件续读复验](2026-12-21-92-field83-avd-readiness.md)|feat/plan-history|Dot 子代理|专用模拟器准备与固定包|
|[2026-12-21 · Pocket 83 双向语音现场验收前置门槛](2026-12-21-87-pocket-field-voice-gate.md)|feat/plan-history|Dot 子代理|Android 固定候选的软件语音门禁|
|[2026-12-20 · 日常候选与改期冲突](2026-12-20-64-conflict-gate.md)|feat/plan-history|Codex|统一交付复验|
|[2026-12-20 · P9 原位密钥单回包进入受限私域](2026-12-20-75-p9-private-device-bundle.md)|feat/plan-history|Dot 子代理|独立私域设备候选、隔离验收和可执行准备|
|[2026-12-20 · Pocket 原文撤回](2026-12-20-46-pocket-history.md)|feat/plan-history|Codex|双端普通原文撤销与重连|
|[2026-12-19 · 双端改期冲突处理](2026-12-19-35-pocket-conflict.md)|feat/plan-history|Codex|P9/P10 手机与电脑分别改期|
|[2026-12-19 · 经历回忆](2026-12-19-08-recall.md)|feat/plan-history|Codex|P3 对话回忆和证据验证|
|[2026-12-19 · 话题跟进](2026-12-19-05-followup.md)|feat/plan-history|Codex|P3、P8 跟进预览与评测|
|[2026-12-19 · 自然经历与本地资源](2026-12-19-03-natural.md)|feat/plan-history|Codex|P3、P8 与资源核对|

## 开工

核对分支、HEAD、暂存、未暂存和未跟踪文件，保留原改动。按[模板](TEMPLATE.md)新建 YYYY-MM-DD-NN-topic.md，使用本机日期、至少两位序号（超过99自然扩展）和小写英文短横线主题。登记为“进行中”，链接前序记录。无写入权限时将交接内容交给主代理登记。

## 进行与收尾

- 阶段完成、失败或暂停时写清结果、剩余进程、产物及重试条件。多人各自记录，主代理汇总。只记必要事实和相对路径，不写私人内容、凭据或机器路径。
- 按维护约定运行回归和文档检查，另跑 git diff --check 和 git diff --cached --check。区分本轮实测、历史证据和未测项。状态改为“已完成”“待接手”“待用户”或“受阻”，写明接手第一步与成功条件。
- 产品能力、默认入口或验收结论变化时更新速览对应行。具体经过留在交接，速览不追加逐轮日志。
