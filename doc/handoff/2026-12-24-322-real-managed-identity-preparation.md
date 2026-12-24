# 2026-12-24 · 真实双口令身份与证书准备 #322

状态：已完成

## 任务与基线

- Dot，feat/plan-history，HEAD cb2dc4a；承接 #314/#319/#321。本人 20:40 明确批准实际新身份及证书准备，不停旧服务、不变更旧身份或系统信任。

## 改动与决定

- 使用已经 Windows/WSL 双端同摘要冻结的 #321 源码包。PC 与 ECS 分别产生新的尚未登记节点及本机安全随机凭据；原双端8CSR复用、原四身份和旧未完成 CA 保留。统一本人离线恢复口令签发5CA/8叶，证书计划365天。日用登录口令待正式绑定再由本人输入。

## 验证与限制

- 实际两端原 CSR SHA 均一致，原 ECS Web/edge active；固定新安装路径尚未存在，ECS 真实非root服务UID999/GID983，OpenSSL pin 仍一致，systemd 259 支持 systemd-creds，原主机 credential.secret 尚未创建。PC 私有父 ACL 已保护。未触旧服务或业务正文。

## 断点与下一步

- 独立验证源槽、准备托管节点及开本人一次隐藏恢复口令的公开签发窗口。所有登记、信任安装、停写冷备和正式切换另批。
- 双端 #321 真实独立槽均通过外部 attest-slot（297文件，同manifest SHA，startup_granted=false）。ECS 新签名身份/随机凭据在本机创建并实际用 host-key 加密往返校验通过（服务UID999/GID983）；PC 新身份、CurrentUser DPAPI 实际生成并通过绑定校验，三文件 ACL 仅 SYSTEM/Administrators/OWNER RIGHTS。两端未启动任何新服务。
- 已启动本人一个 
ew-with-tls 交互窗口，原 CSR SHA固定，365天证书，待本人 CREATE RECOVERY、隐藏恢复口令双输和精确摘要确认。不得代填或读取口令。

- 20:44 本人完成统一恢复口令签发。已核验公开签发 JSON 与两CSR SHA、5CA/8叶、365天；新root/owner公开指纹核验。通过原受信SSH复制仅公开证书，ECS独立 SHA 相等，服务用户0600。已开同一终端顺序 install-pc/install-cloud，等待本人两条无密码公开安装确认；不装 OS 信任，不启动服务。

- 20:50 本人完成两端公开证书确认。PC/ECS各四张叶证书的DER SHA均匹配签发公开pin、有效至2027-12-24；两端实际片段存在，未启服务或安装OS trust。重新从root公开DER计算SHA并核对public.json，已给本人独立查询命令。原两服务 active。
- 下一阶段只读预检：两端19443–19454范围无监听，PC C盘约15.9GiB可用、ECS 35GiB可用。任何正式安装/维护与停止写入另批。本轮身份与TLS准备已完成。
