# 2026-12-24 · 正式双端候选及运行证据 #329

状态：已完成

## 任务与基线

- Dot，feat/plan-history，HEAD cb2dc4a；承接 #328，本人22:03批准两端精确plan创建正式候选，原件/冷备不动，不启服务。

## 改动与决定

- 只重演新私有候选，最小权限移交与内部启动签发准备证据。保留旧三单元mask。

## 验证与限制

- 执行管理员真实prepare-candidate，收据明确started=false；实际日用身份prepare-evidence。无模型、QQ、API。

## 断点与下一步

- PC管理员脚本、ECS root SSH，再核真实普通用户权限和准备证据。
- ECS正式候选重演已成功（31原话，启动false，独立state/floor/witness/receipt）；仅七个新文件与五个新叶目录移交原UID999/GID983。新peer空叶及证据叶独立，管理员父0710及必要配置0640。首轮非root证据因SSH继承/root cwd导致spawn拒绝；改为实际固定可读槽cwd，不改权限或代码后prepare-evidence通过，startup_allowed=false，旧三单元持续mask。准备证据按SHA经既有受信SSH移交本人PC私有审阅目录，未输出业务正文。
- 云端已准备，PC管理员操作目前无回执。保留旧原件，等待本人完成 pc-prepare329 后立即核对回执再以真实非管理员用户生成准备证据；现有新旧服务均不启动。
- 本人22:21完成PC实际管理员候选及最小运行权限；原日用非管理员身份经固定入口 prepare-evidence 成功（证据、配置、独立初始状态摘要齐全，startup_allowed=false）。双端真实身份和 mTLS lane 当轮核对，准备签发登记的只读提案未签名。
- 下一步由本人隐藏输入一次恢复口令，分别审核登记及内部运行grant；签发有效期截至2027-12-23 20:44:40本地（最早已签TLS过期前一天），不自动开启外部能力、不在聊天传送口令。
