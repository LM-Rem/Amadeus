# 2026-12-24 · Windows 独立 OpenSSL 准备 #298

状态：已完成

## 任务与基线

- 18:32 UTC+8 本人明确允许“准备独立新版 OpenSSL”。只下载/校验/独立解包及合成工具验证；不覆盖原Git，不改 PATH/ACL/正式信任，不生成真实身份或部署。#297 双平台冻结已成。

## 改动与决定

- 从官方 Git for Windows v2.56.1.windows.2 签名发布 https://github.com/git-for-windows/git/releases/tag/v2.56.1.windows.2 取 `Git-2.56.1.2-64-bit.tar.bz2`。官方归档 SHA-256 `72af905d9b890c0d3f9d5107dad790cc9a6218d9fd66514556cb790e5ea91875`，实际207515373字节，同SHA后再提取。全新用户独立工具路径，不碰原git；归档留作来源复核。只从官方归档按精确路径提取native ucrt64 OpenSSL及同目录DLL、配置和legacy provider；拒链接/重复/越界，42文件、49948996字节。未执行完整Git安装器或其他项目程序。

## 验证与限制

- 原 Git 2.49.0/嵌入3.2.4不改。新 native CLI OpenSSL 4.1.0 (23 Oct 2026)，default provider active，EXE SHA-256 `7ac505eb2e164fabcc9a7dd9acd1e1baba80e6c805167483adefc771430b6f15`，固定已核验官方归档来源、同包 DLL；工具目录没有正式管理员信任 pin，后续真实安装前需保护其不可被未授权主体改写且重新验证来源/摘要。
- 用 #280 实际 `OpenSSLVerifier` + `generate` + `EncryptedIdentitySigner` 在一次专用 TemporaryDirectory 生成**仅合成**的加密Ed25519、签/验签，同签名篡改拒绝，测试证据 true，临时目录正常清理；未产生或打印正式私钥/口令，未访问ECS或其他业务系统。

## 断点与下一步

- 本人已收到工具结果；已单独询问是否现在亲自完成Windows root/owner/PC三套真实身份（隐藏输入至少16位，不交给Dot），需要单独授权新专用身份父目录ACL及实际生成。ECS cloud身份必须另在ECS本机生，不复制PC私钥。实际安装信任、旧库停写冷备、选举、转换及启动仍各自批准；现网运行不受影响。