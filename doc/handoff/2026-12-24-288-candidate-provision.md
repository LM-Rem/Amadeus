# #288 从密封冷备重演并准备独立运行候选

状态：已完成

## 任务与基线

- 承接 #252、#280、#281、#282、#283、#287。开工前已核对 AGENTS、README、交接索引及关联记录；工作区 feat/plan-history 有大量他人未提交修改，均保留。此轮只用临时合成源。
- #252 的输出只允许离线核对；本轮不重命名、不移走 INSPECTION_ONLY，不在该目录加 READY，不更换旧写者。

## 改动与决定

- 新模块 `amadeus/web_component_candidate_provision.py`；#252 增加内部、默认不可从 CLI 选择的固定 pair 重演选项。以 #281 已封存、双端同一捕获批次的冷备和已批准 all_eligible 精确原话集合重跑同一个转换器。旧转换为 add 随机选择 UUID 并记录写入时刻，重演只复用这两项非业务字段；用户文字、原始发生时刻、归属、日程历次版本及永久撤回都从密封冷源重建。绝不把旧助手说法当成记忆。
- 核对原双份 inspection 的 schema、事件、所有投影表/边/删除集合、floor 与报告。候选数据库来自重演输出，不复制原 inspection 的 SQLite 页面。新的 epoch 生成两端一致的候选初始印记，只写私有临时重演库及其 floor；不改原库。为每端**独立新建**模型无关的搜索库、admin 目录、双节点外部 witness 和 native 同步回执（0/0，从未虚构已同步）。先写准备证明，最后才写受保护的 READY。中途失败不启动、不自动覆盖或重用残留目录。
- #282 在冷源评审时独立重演；初次 prepare-evidence/provision-peer-ledger 再对目标数据库实际逻辑投影比对。正常有写入后的 run/restart 则由签名账本及 witness 判定当前水位，不要求与初始静止快照相同。
- 非公开节点 CLI 仅通过已安装、OS 保护的 #282 启动器。原源、旧写者隔离清单、QQ 原库及冷备保留，临时读取不创建网络请求、不启动模型、不发 QQ。正式准备只允许宿主本地管理员、TTY 及精确计划确认；**准备不等于签发、迁移上线或启动授权**。

## 操作接口（本轮未执行真实操作）

前置：已复核并固定的新代码槽/发行包、双端 #281 同批密封副本及完整 #252 inspection；配置中的 selection.manifest 指向精确名单，activation.peer_readiness 指向原 inspection 目录内 inspection-manifest.json，activation.cold_backup_manifest 指向本版 #282 冷源评审摘要。各端的 state、floor.parent、witness.parent、sync.receipt.parent 必须是四个尚不存在且彼此独立的新目录；它们的父目录须预设为受保护私有目录。不得将旧业务目录/代码槽/inspection 当作输出。

在每端各自已保护的本地管理员控制台，将示例中 <…> 替换为该端已经核过的私有路径；这里的 bootstrap 绝不是工作区内脚本：

```text
python -I -S -B <installed-bootstrap> plan-candidate --cloud-cold <cloud-cold> --pc-cold <pc-cold> --inspection-floor <inspection-floor>
python -I -S -B <installed-bootstrap> prepare-candidate --cloud-cold <cloud-cold> --pc-cold <pc-cold> --inspection-floor <inspection-floor> --owner-confirm <exact-plan-sha256>
```

先复核第一条的节点、选择数、目标绑定并获取明确 owner 允许，再单次执行第二条。拒绝时保留原始状态，先核对提示，不要删旧数据或放宽隔离。两端都 prepared 之后还要走 #282 prepare-evidence、#280 单独签发与双端互证，不要手工造密钥、标记或回执来代替缺项。

## 验证与限制

- `tests/test_web_component_candidate_provision288.py` 用真实的合成双进程冻结/封存，真实 #252 和 #282 函数；由冷备重演直达两个可被 validate_existing、WitnessBoundStore、ComponentMemoryIndex、PeerReceipt 接受的新候选。双份 witness 均能核实对端初态；原冷备、QQ 与 inspection 字节不变。
- Windows、WSL 首轮各 3/3。覆盖自报目标摘要不实、额外投影、错误确认摘要、旧写者不满足、路径重叠/重跑不覆盖。增强回归与整链结果以本记录后续更新及 #287 的独立报告为准。
- 不等于真实迁移、不含安装信任根与签发、生产冻结、真实私有 Windows ACL/管理身份演练、生产网络、真实账号或付费。整链安全性仍依赖 OS 私有路径、独立 owner 授权和两端不同时回退的已接受限制。

## 断点与下一步

由主控在新冻结候选中纳入新模块和 #252/#282 变更，交 #287 联合验收。完整可信材料、双端精确授权与窗口尚未具备前，只做离线工程及合成验证，不处理日用历史、不停生产。

**阶段收口**：增加已撤回日程（两端 tombstone、不可检出旧助手）、实际运行入口首次投影复核；Windows 18/18、WSL Ubuntu 26.04 18/18 通过（#288、#252、#281 三组）。两套独立候选的对端 witness 可互验；重复准备不会覆盖目标。只读规划结果在本机终端列出四个候选目标以便 owner 核对。未对真实 PC/ECS 业务状态执行任何步骤。连贯运行、签发和真实环境范围以 #280/#282/#283/#287 为准。

### ECS：管理员准备不等于让服务以 root 日用

当前实现要求管理员 TTY 运行 plan-candidate / prepare-candidate；不要尝试用非 root 绕过这道检查。#288 的 0700/0600 在 root 下创建时归 root，**不能**直接宣称非 root 服务可启动。以下仅为受控安装步骤，未在真实 ECS 执行：

1. 从既有、已复核的 systemd 单元读取具体 User、Group（`systemctl show <unit> -p User -p Group -p DynamicUser`），再以 `id <user>` 和 `getent group <group>` 核对固定的非零 UID、GID 和专用组成员。禁止空身份、root、DynamicUser 或与无关程序共用的账号/组。旧库/旧 QQ 仍只保留原服务身份原本具有的权限；不要改其 owner、ACL 或 mask。如果 Web 与 QQ 原来是不同身份且没有单个已授权非 root 身份支持必要旧锁，应停在此处，不能借 root 日用来跳过。
2. 新建各输出专用容器父目录，仅 root:root、0700；管理员按上方两步装配。按 plan 逐字对照 4 个路径和 PREPARATION288 摘要，确认全部为本次独占创建、非符号链接、普通文件单链接、未夹入其他文件。不得使用递归 chown、通配符或把 /var/lib/Amadeus 整树移交。
3. **只在这些新容器上**，由管理员设置父容器 root:<专用组>、0710（组只遍历，不能列表、创建或替换子目录）。不得对旧容器、凭据或代码槽作这项变更。对本次新建的以下**明确路径逐项**以 `chown --no-dereference <uid>:<gid> -- <exact-path>` 设置 owner：state、state/admin、floor.parent、witness.parent、receipt.parent（0700）；state/native.db、state/search.db、floor、witness、receipt（0600）；state/COMPONENT_DAILY_READY.json、state/PREPARATION288.json（0400）。这两个标记不是权限根，签名与独立固定的证据仍是权威。再次 prepare 不应覆盖旧结果。
4. 对尚不存在的**新** peer ledger 及其 floor 设置额外的独立父目录（非上述四个叶目录）。上层仍由 root 控制，叶目录属于指定服务 UID、0700。先用该非 root 身份完成 prepare-evidence，将只含摘要/水位的输出提供 owner 审批；ROOT/owner 在独立位置签发。签发之后由**相同的固定服务 UID**运行 provision-peer-ledger，使两个新文件天然属于该账号、0600（执行时 umask 077）；随后仍由该 UID 运行 run-internal。不要由 root 代建 ledger 再忘记移交权限。实例节点私钥/证书仅按预审设备身份单独供给；root/owner 的签发私钥始终不发给服务。
5. 切换前逐项做主体权限负/正检查：`namei -l -- <path>` 检查所有祖先；以 `runuser -u <user> -- test -r <file>` 检查核验清单、受信公钥、受审归档/槽及需要的成熟副本可读，以 `test -w` 核对新 DB / floor / witness / receipt 和新 ledger 叶目录可写、控制根/槽/签发文件/退役和原业务路径的父目录**不可写**；`test ! -r <owner-private-key>`。旧路径已持久退役、保留文件的旧锁能力与源内容不可混淆。#282 对证明输入的某些文件严格要求 0600；如果冷备属于 root 而服务读取会失败，不得 chmod 原冷备、递归授权或开放整个备份树。应在形成签名配置前为服务准备**专用只读内容副本**（新目录独占、文件单链接、逐文件与 #281 固定 SHA 比对、仅服务账户 0400、公开控制资料不得给服务写），并将 #282 legacy.cold_* / qq.cold 指向这些副本；管理员保留独立密封原件。
6. 最后必须以真实 service User 的有效 systemd 环境复核（包括 LoadCredential、沙箱路径/只读挂载和旧锁），检查不读签发私钥、不写控制根或旧库内容、能读准备凭据和创建自己的 ledger，以及能在隔离新状态中启动/重启。root 或同身份临时目录测试不能代替这一条。权限或旧锁不满足即阻断，**不作 root 回退**。此项目前未在真实机器验收。
