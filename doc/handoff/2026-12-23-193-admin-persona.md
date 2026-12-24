# 2026-12-23 · 节点私有人格版本与固定协议预览 #193

状态：已完成

## 任务与基线

- Dot 子代理，feat/plan-history，HEAD b8738aa；前序 [#190](2026-12-23-190-qq-budget-release.md)。只处理节点本地后端人格，保留其它未提交工作。

## 改动与决定

- 新增 `amadeus/web_admin_persona.py`、`tests/test_web_admin_persona193.py` 和[节点人格编辑与回滚](../节点人格编辑与回滚.md)。版本化保存 `personaId` + 风格备注，白名单内置 5 张卡原样保留。CAS 修订，保留最近 24 版及 0；rollback 追加新修订，不覆盖历史。无自动部署、上传、同步或收费请求。
- `PersonaAdmin(path,default_persona=…).get()/save(expectedRev,personaId,instructions)/rollback(expectedRev,targetRev)` 供后台使用；`.snapshot()` 和 `.is_current(rev)` 供模型工作流冻结与复核；`apply_instructions(prompt,note)` 对空备注完全透明。仅给本节点私有目录的 SQLite 文件，首次默认预览、快照不写盘。损坏或不安全路径失败关闭，不重置。
- 本地模板预览使用当前卡和正式无记忆提示构造器，不查真实对话、日程、密钥等信息；风格备注是单个 JSON 字符串，所有原协议/安全要求完整保留。清单仅展示两个未来设计的能力，无启用、调用或修改接口。权限必须由实际服务检查；不声称自然语言能强制模型始终遵守风格。
- 本模块无站点启动逻辑。后台接入/鉴权和推理链由父线集成。可撤销为默认修订或不挂载后台功能，既有人格文件、聊天和设置原样保留。原仓库未提交修改全部保留。

## 验证与限制

- `python -B -X utf8 -m unittest tests.test_web_admin_persona193 -q` Windows 8 通过、1 个 POSIX 权限测试跳过；WSL Ubuntu 使用 `TMPDIR=/tmp` 9/9 通过。独立进程同步竞争首次写、四线程竞争、跨实例/重启读取和版本回滚、路径及凭据形态拒绝、恢复旧提示、固定协议不可替换、空备注不改模板。无真实数据、模型、浏览器、QQ、API 或部署。
- 秘密形态筛选不是全面检测；不可填密钥。节点 SQLite 依赖 Windows 当前用户 ACL 或 POSIX 所有者私有目录、文件权限，不提供磁盘加密。真实浏览器和 Cookie/CSRF 归后台集成测试，未声称本分支已验，索引及整仓回归由主控统一运行。

## 断点与下一步

- 交给主控/#192 集成：将当前 rev 与本轮生成绑定、提交前复核；仅后台鉴权后展示无记忆示例，不能把它当作实际私人聊天的原始记录。未启用真实服务器或工具。
