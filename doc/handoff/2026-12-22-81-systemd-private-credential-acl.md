# 2026-12-22 · systemd 单一服务身份凭据兼容

状态：已完成

## 任务与基线

- Dot 子代理，feat/plan-history@ba7fe80，承接 [#79 日用离线候选](2026-12-22-79-daily-service-candidate.md) 及 #80 回环现场；不改冻结包、不远程部署，保留所有既有修改。根登记。

## 改动与决定

- [固定输入构建器](../../tools/build_daily_credential81.py) 校验 #79 最终外包 SHA、嵌套运行包和原凭据模块 SHA，再精确生成一个兼容既有 `ops79.py stage` 的新槽；只改 `amadeus/web_provider_service.py` 和自动生成的 manifest。原 #73 源码、#79 运维/构建器、旧内外包不变。旧版本全包仍能按原逻辑重建，AMF1/AMB1 及初始可信检查点不迁移。
- [新凭据分支](../../deploy/daily-credential81/credential_guard.py.inc) 仅用于真实 `/run/credentials/amadeus-daily79.service` 的独立只读挂载，要求路径规范、由 root 管理且不可被组或其他用户写入。目录为 root:root 0550、仅认可文件名、root:root 0440、单个硬链接的常规文件；目录不允许默认 ACL。按**打开的同一对象**核对 Linux 版本 2 的精确 access ACL：owner 和唯一命名服务 UID、mask 分别为目录 r-x / 文件 r--，owning group 和 other 均无权限，不准其他命名 UID/GID。缺失、不可解析、读取失败一律不按 ACL 例外通过。原 0500/0700 私有目录、0600/0400 文件规则保留；不扩展到任何业务文件或状态库。
- 模拟及显式配置的状态检查先验证完整允许清单中每个文件的类型、元数据/ACL，检查不会读取 password、TLS key 或 API Key 正文。真正读取前还会在同一文件描述符复核权限和 ACL。没有新增放行供应商、远程监听、账户、费用或第三方资源。

## 验证与限制

- 本机 WSL Ubuntu 26.04.1、systemd 259，对三个合成凭据实测：挂载只读且为 mountpoint；0550/0440、UID/GID 0、nlink=1、服务身份可读。现场主控另行确认同类 ACL。仅在本地临时创建固定名 transient 单元，独立挂载和网络命名空间、无权限能力、无出站，只映射临时测试工作区和合成凭据；没有安装单位或占用主机同名真实端口。
- [真实 systemd 夹具](../../research/clients/ecs81_systemd_fixture.py) 使用原 #79 冻结 `ops79.py`：正常 stage/activate、初始化和独立备份，随后旧槽 check 拒绝→切入新槽→真实 systemd 传入相同检查点和受限凭据 check 通过→启动并经私有网中受信任 TLS 的 /api/login 成功且获 Secure cookie。终止自有单元并确认它已回收。第一次测试已到 check，但测试误将 JSON 空白视为失败；改为解析 JSON 后整段通过，不改运行包。
- `python -B -X utf8 -m unittest -v tests.test_daily_credential81`：Windows 2 通过、3 个 Linux 专属跳过；WSL 非 root 5/5。否例覆盖普通组读、缺/额外/重复 ACL、错误 UID/owner/group/mask/other、默认 ACL/xattr 异常、可写或非指定挂载、state 误用、链接及换 inode、额外权限位；额外验证 readiness 检查拒绝错误 key 元数据且不读取 key 正文。Windows、WSL 重算新运行包及独立 Get-FileHash 均为 `3a548e5e47a588f884f90206274ecfb85d0b5ad4b6293224aa5d3466823b33e7`，738352 字节。
- 未由本子任务访问真实 ECS，未部署、使用真实凭据或发出供应商请求。上云切换、已批准回环认证/重启验证、备份与停止由 #80 主控记录；不声称公网开放。

## 断点与下一步

- 纯运行包 `build/daily-credential81/3a548e5e47a588f8/Amadeus-Daily-Runtime.zip`，预期上一槽为 `16204f5e4a2f7b61266b0287575626b798031dbf709c855c161f234610abffb8`。本地工作已结束；没有常驻进程，无须用户操作。若回退，旧槽在这种真实 systemd ACL 下已知不能启动，回退只是保持代码可选和数据/计数不变，不是可用服务保证。