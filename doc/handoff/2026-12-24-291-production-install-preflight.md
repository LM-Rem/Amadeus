# 2026-12-24 · PC/ECS 正式安装只读预检 #291

状态：已完成

## 任务与基线

- 18:05 UTC+8 本人明确批准“双端只读安装预检”，仅当前实际服务身份、目录权限、同步聚合、已安装 OpenSSL 核验；不许停服务、改状态、读正文/凭据、生成身份或付费。#284 已冻结，#290 QQ正式模式仍独立开发。

## 改动与决定

- 复用 #256 metadata-only 观察及既有严格已知主机 SSH 只读命令。PC 当前 Windows 用户专属 state，ECS amadeus-daily79 与 edge 均 active。没有上传文件、写业务、重启或生成密钥。

## 验证与限制

- 双端仍52事件：43 chat、7 agenda、2 delete，PC head2/received50/confirmed2，ECS head50/received2/confirmed50，局部无 held/unstable/旁文件；只是聚合匹配，不证明正文逐字相等，实际停写后需再核对。QQ inbox及dialogue各9 done，无 pending/claimed/reserved/uncertain；云文字1/16、主动0/16，未改变/重置。
- ECS 旧业务和QQ库全部同一非root日用服务 UID999/GID983；两个旧根0700、六文件0600，符合 #283 受限所有权迁接前置。边缘和日用服务不动。PC 原根及state属当前用户、DACL保护；三旧SQLite均继承专用权限，未发现宽泛主体有读写允许。仅审查现有 ACL/属主，不证明新受保护目录已安装。
- ECS `/usr/bin/openssl` 3.5.5，`dpkg -V openssl` 零异常输出。Windows 已装 Git for Windows 2.49.0，内含两个 3.2.4 openssl；native mingw64 可运行，EXE Authenticode NotSigned；既有本机二进制SHA只能测量不能单独证明出处。官方 https://openssl-library.org/post/2025-11-25-eol-32/ 显示3.2自2025-11-23结束支持。建议从官方签名release https://github.com/git-for-windows/git/releases/tag/v2.56.1.windows.2 按发布SHA核验独立便携包，不覆盖现有Git或PATH。另请本人授权下载，未执行。

## 断点与下一步

- 用户收到只读结果。等待独立新版OpenSSL准备许可；如许可，只安装隔离工具并验证，不自行创建真实root/owner/节点密钥、信任配置或修改生产。真实密钥注册/维护窗口/冷备/迁移/实际部署仍需另外授权。原日用无中断。