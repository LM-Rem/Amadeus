# 2026-12-24 · ECS 独立节点身份生成 #303

状态：已完成

## 任务与基线

- 本人18:54确认 PC 三身份创建成功、公开指纹与 ACL 元数据检查通过。18:55明确允许“准备 ECS 身份登记”，仅新独立目录、上传已审纯代码、在实际ECS让本人交互创建自己的 cloud identity，口令不传给Dot。未批准停机、读取正文/既有私钥、迁移、安装信任或新正式服务。

## 改动与决定

- 经固定现有 SSH 主机校验、BatchMode上传已冻结#301纯代码包 SHA `975a7e01d94ea4c3190f48813ca8819a8b5a2e7f4a81c8a902ee36af17a7cded` 至全新独立 root 管理代码目录；新独立cloud身份父目录归实际原服务 UID999/GID983、0700，不碰原工作库或原QQ路径。
- 远端归档逐SHA校验通过，ECS已知OpenSSL SHA一致，外置 bootstrap 源槽核验279文件、startup_granted=false。用 `runuser -u amadeus-d79` 实际非root身份和独立受保护父目录运行 `check-cloud` 成功（无写入）；原日用service、HTTPS edge仍active。
- 打开 Windows 可见的独立严格SSH `-tt` 终端，ECS原非root服务身份从核验代码槽执行 `new-cloud`。机主输入 `CREATE CLOUD` 以及第四套隐藏口令、重复确认；不复用root/PC口令，不在命令/输出日志记录私钥及密码。cloud私钥留ECS。

## 验证与限制

- 实际准备文件、目录和账号验证通过，现有服务未重启。等待本人操作；不声称真实cloud身份已生成，在完成确认前不读其私钥/公开文件内容。

## 断点与下一步

- 本人确认后只检视 public-cloud 的公开指纹及ACL元数据，不读取真实私钥或口令。随后还需要分开的真实TLS配对、受信安装、停写和冷备/影子转换、签发运行许可。现网保持原状。
- 18:57 UTC+8 本人确认cloud身份生成完成。经原固定SSH，只读 public_summary 显示role=cloud及独立公开SPKI，protect()检查实际非root创建的目录及公开/加密私钥文件元数据通过（openedPrivateKey=false）。原 madeus-daily79.service、madeus-ip-edge.service 两个仍active。未读私钥、不上传/下载私钥，不配置口令持久化或签发正式许可。本机与云端身份均准备完，下一步独立通信证书/入口规划#304/305（仅先工程/合成，不生成真实TLS或停机）。
