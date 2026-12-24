# 双端 TLS 离线准备助手（#304）

本工具不启动、删除、停止、重启任何服务，不调用网络，**不安装系统信任，不替换现有证书**。它独立于 #295/#300 的机主、控制根和节点 Ed25519 签名身份；不要混用私钥或目录。所有地址仅固定为 `localhost` / `127.0.0.1`，实际外网、域名边缘、隧道、端口和正式迁移另外确认。

## 真实入口需要哪些身份

|CA（每行独立新CA）|server 叶证书|client 叶证书|
|---|---|---|
|browser-pc|PC 浏览器 HTTPS|无|
|browser-cloud|ECS 浏览器/内部 HTTPS|无|
|native-sync|ECS 原生同步|PC 原生同步|
|admit-pc|PC 已登记互证入站|ECS 到 PC|
|admit-cloud|ECS 已登记互证入站|PC 到 ECS|

合计 5 个 CA、8 片叶。QQ checkpoint 的当前候选使用 **admit-pc 原已登记 mTLS 身份**、独立端口和独立签名/授权语义；现有 `FormalDualGate._lane` 明确要求这一套 pins，不能替换成第三方未注册 QQ 专用证书。浏览器 CA 不自动导入浏览器或 OS 信任库，现有公网 HTTPS 证书不变。

## 1. 两台机器只创建各自 TLS 请求

前置：已独立验证 OpenSSL 二进制和完整发行物（Windows 用已经确认的新版隔离工具，ECS 使用核验过的 Linux OpenSSL）。私有父目录必须通过 #295/#300 ACL 或本机 UNIX 0700 检查，TLS 新子目录未存在，不在项目、同步盘、普通备份和管理员信任安装目录，不是 root/owner/pc/cloud Ed25519 身份位置。ECS 使用真正将持有 TLS 私钥的服务账户，在它明确拥有与保护的本机目录中操作；最终实际运行文件的所有权不能仅靠管理员创建来替代。公网与现场权限不是此工具自动设置的。

在 **本机 Windows** 已核对源码根内，机主终端：

```powershell
python -B -X utf8 -m tools.component_tls_workflow304 new-pc --directory $PCNewTlsDir --openssl $OpenSSL --openssl-sha256 $VerifiedOpenSSLSha --out-new $PCPublicRequests
```

核对目标新目录和列出的四个角色后，输入 `CREATE PC TLS`。只有 TLS **私钥**在本地每个角色目录，外部运行代码必须能无交互加载，所以这 4 把运行私钥是未加密 PEM，由专用私有 ACL/0700/0600 保护，绝不是 #295 签名钥匙或 CA 加密根。

**ECS 自己的已核验终端**：

```bash
python3 -B -X utf8 -m tools.component_tls_workflow304 new-cloud --directory "$NEW_CLOUD_TLS_DIR" --openssl /usr/bin/openssl --openssl-sha256 "$VERIFIED_SHA256" --out-new "$CLOUD_PUBLIC_REQUESTS"
```

输入 `CREATE CLOUD TLS`，只创建该机器四套 TLS 请求。Windows 与可识别 WSL 不能代创建 cloud。不能仅凭 Linux 内核声称其为真实本人 ECS，需本人核对管理通道。

两次都输出公开 CSR JSON 文件的 SHA-256 和各角色 CSR/公开钥 SHA-256。只交换 `--out-new` 对应的公开 JSON（各含四个 CSR）；**不复制其 TLS 私有目录、private.key、离线 CA 私钥或原 Ed25519 身份**。通过已验证独立管理通道核对两份导出公文的完整 SHA256；如果发送/返回摘要来自同一待验资料而没有独立确证，不签。

## 2. 控制端一次离线签发

机主 PC 确定全新独立 CA 私有目录和全新公开签发 JSON 输出（不在 CA 私有目录内）。示意 90 天叶有效期、CA 97 天；实际值由机主明确决定，允许 1～365 天叶期。期限不是自动续约。

```powershell
python -B -X utf8 -m tools.component_tls_workflow304 issue --directory $NewOfflineCaDir --openssl $OpenSSL --openssl-sha256 $VerifiedOpenSSLSha --out-new $IssuedPublicCerts --pc-requests $PCPublicRequests --pc-requests-sha256 $CheckedPCRequestsSha --cloud-requests $CloudPublicRequests --cloud-requests-sha256 $CheckedCloudRequestsSha --days 90
```

程序核对公文 pin、CSR 自签名、公钥/角色、八把唯一密钥，**先展示** 5 lane/8 leaf、两公文摘要、每个角色 CSR/公钥摘要和有效期。仅当机主重新输入所示精确 confirm_sha256 后，才生成五个独立的 RSA 2048 CA 加密钥匙（每个不同密钥，一套专用 CA 口令，终端两次隐藏输入至少 16 位 ASCII；不要复用先前 Ed25519 密钥的口令）。固定 CA pathlen=0；叶使用 RSA 2048、固定用途 serverAuth/clientAuth 之一、CA:FALSE 和 localhost/127.0.0.1 SAN，忽略 CSR 自报扩展。程序自行核验证书链与公开钥绑定。

输出公开签发 JSON 的完整文件 SHA 和各证书 DER SHA；该 JSON 仅包含 CA 公证书及叶证书，**不**包含任何私钥。可通过已确认通道上传至 ECS，并独立核对完整摘要。

## 3. 两台机器各放回自己的公证书和配置片段

PC：

```powershell
python -B -X utf8 -m tools.component_tls_workflow304 install-pc --directory $PCNewTlsDir --openssl $OpenSSL --openssl-sha256 $VerifiedOpenSSLSha --local-requests $PCPublicRequests --local-requests-sha256 $CheckedPCRequestsSha --issued $IssuedPublicCerts --issued-sha256 $CheckedIssuedSha --out-new $PCNewConfigFragment
```

ECS：

```bash
python3 -B -X utf8 -m tools.component_tls_workflow304 install-cloud --directory "$NEW_CLOUD_TLS_DIR" --openssl /usr/bin/openssl --openssl-sha256 "$VERIFIED_SHA256" --local-requests "$CLOUD_PUBLIC_REQUESTS" --local-requests-sha256 "$CHECKED_CLOUD_SHA" --issued "$ISSUED_PUBLIC_CERTS" --issued-sha256 "$CHECKED_ISSUED_SHA" --out-new "$CLOUD_CONFIG_FRAGMENT"
```

先检查本机原 CSR、原 TLS 私钥公开部分、签发 leaf、有效链/用途或主机名和发行公文全部匹配；只在本人输入 `INSTALL PC TLS PUBLIC` / `INSTALL CLOUD TLS PUBLIC` 后，把 CA/叶公文件写到原本机每个角色子目录，禁止覆盖任何已存在文件，不安装浏览器根、不启动服务。分别输出独立配置 JSON：真实本机绝对 `target.browser_cert/browser_key`、`browser_ca`、`sync.(ca,cert,key,local_pin,peer_pin)`、`setup.server_lane/client_lane`、`qq.lane/peer_lane`、该次所有公证书 pins。没有监听端口或迁移、运行授权。

如果任一步中断/部分写入，保留原资料原路径供审核，不删除、不混用、不自动重新签发；若名称已存在，不能覆盖。管理员受信目录安装、真实证据核对、原服务迁移和生效各有独立许可。
