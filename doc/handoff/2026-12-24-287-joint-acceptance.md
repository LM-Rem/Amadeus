# 2026-12-24 · 正式双端组件源槽联合验收 #287

状态：已完成

## 任务与基线

- 接续 feat/plan-history，HEAD cb2dc4a，#280 至 #289 与主分支已有未提交修改；本轮不覆盖他人核心源码、不提交、不推送。读 #283 与最新模块、交接规范、原需求边界。目标是贯通冷备、全量合格用户原话、双端正式签批、真数据面、内用 Web/PC、恢复和原 QQ 保留；只用合成临时数据与进程，不接触正式旧源、ECS/SSH、密钥、模型、付费服务或外部消息。

## 改动与决定

- 新增 `tests/test_web_component_joint_acceptance287.py`。真实 #284 临时 allowlist 源槽及 `python -I -S -B ... attest-slot`，额外文件拒绝；真实双进程 #281 密封八个冷源并 #283 原路径退役，按 #252 all_eligible，#282 `review_cold` 校验和 #288 独立重演/装配（错确认摘要拒绝、保留原 inspection），真实 #280 根/owner/双节点独立合成加密私钥签批与 mTLS。两个独立子进程从抽取槽 import #282 同一浏览器、签名 listener 与 native sync；浏览器 cookie/CSRF、共享 CSS/原话/日程、合成 PC 问答和事件复制、旧写者锁、两次固定端口 SIGKILL 冷启后恢复与删除不复活、旧柱栅被篡改返回固定 503、旧 QQ 四库 SHA 和额度 1/16 均检查。测试驱动运行中同一维护函数以控制崩溃窗口，绝不将临时目录假装成正式 OS 安装；不修改或安装 trust 根。
- 实测抓出 #282 固定 HTTPS 端口在 POSIX TIME_WAIT 后失败（Errno 98）；协作后专用 HTTP/mTLS listener 在 POSIX 仅启 REUSEADDR，Windows 保留独占，原端口重新验通过。发现并通知主控 #284 新模块未入 allowlist 或字面 PEM 头误触 scanner、#280 签名只互证不复制、#282 缺日程/撤回/持续复制/错误响应及锁序、#288 无装配/自报转换哈希缺口，均由对应代理修；不冒充在本轮自行修改该源码。
- 本轮补 `amadeus/web_component_legacy_fence283.py` 非 root 云兼容与 `tests/test_web_component_legacy_fence283.py`、`doc/双端正式迁移操作验收.md`。正式云签批 manifest 增 `service_identity={uid,gid}` 正非零数值；管理员持有原普通 blocker(root:gid 0640)、隔离父(root:gid 0710；所有祖先 root owner且非 root 不写)，原根及六库保留同一个原服务 UID/GID 的0700/0600；新服务必须 `require_service_identity()` 验有效 UID/GID，root 不能成为常驻端。该守卫仍是权限/路径/元数据核验，不代替真实停写、ACL/句柄清点、签批；原 QQ 不发消息或修改。

## 验证与限制

- WSL 单独 root fixture：`python3 -B -X utf8 -m unittest -v tests.test_web_component_legacy_fence283.LegacyRetirement283.test_linux_nonroot_original_service_can_hold_sqlite_but_not_replace_blocker` 1/1（2.086s）。只在临时根创建合成原件和目录，真实 runuser→nobody 不可以替换 blocker/管理员父，但能够持 6 个 SQLite BEGIN IMMEDIATE 原件锁并拒第二写者；root 运行拒绝、父目录改0770拒绝、原文件SHA不变，真实服务用户/系统ACL未接触。普通账号与Windows此项跳过。
- 当前临时 #284 名单补 #289 依赖的预验 WSL #287 三项 3/3（26.570s）：完整链及两次固定端口进程崩溃恢复成功。中间失败明确：构建扫描阻断未登记源模块（故意未削弱 scanner）；test fixture 转送私有凭据需保留模式、首次投影检查只用于实际首次准备非重启；HTTPS TIME_WAIT 产品问题由 #282 修正后实测通过。最终当前正式名单无需临时扩展：`python -B -X utf8 -m unittest -q tests.test_web_component_joint_acceptance287 tests.test_web_component_legacy_fence283 tests.test_web_component_acceptance283` Windows 11项（7通过/4平台及root跳过，74.109s），WSL Ubuntu 26.04 普通账号同命令11项（10通过/1root跳过，37.475s），均无失败。独立 WSL root 项额外1通过（上文）。`python -B -X utf8 tools/check_docs.py` 721文档、66需求决策通过；Git diff 检查本轮文件没有空白错误。全仓测试由主控另行汇总。
- 未测：真实双物理域、正式 OS 首次信任/Windows ACL/实际系统服务、真实手机、公网、实际 Gemma/TTS/QQ、跨月长记忆、全部仓库回归；不把合成误称部署。允许同时回退限制照 #273/#276，不自动恢复旧库、旧服务或未知发送。

## 断点与下一步

- 主控补齐 #289 之后两平台相关11项最终通过，独立 root 项通过，不使用临时依赖扩充。本轮合成工作收尾，原服务仍不动。
- 真实迁移前按 [双端正式迁移操作验收](../双端正式迁移操作验收.md) 核原 UID/GID、实际停写/冷备/独立签批，确认新服务非 root、候选部署包与外部发布/媒体/QQ 单独授权；若缺任何必要证据，只保留现状待用户批准。
