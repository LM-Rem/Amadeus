# #304 双端正式 TLS 私钥与离线证书准备

状态：已完成

## 任务与基线

- 承接 #280/#282/#289/#293 及本人已完成的独立机主/节点 Ed25519 身份。只实现离线 TLS 操作助手及合成验收，未读实际身份目录或私钥，未使用 SSH、线上证书、业务、模型、QQ、付费或网络外部服务。主控将独立基于 #301 冻结源码叠加本工具与 #300 后续权限加固。

## 改动与决定

- tools/component_tls_workflow304.py、tests/test_component_tls_workflow304.py、[双端 TLS 离线准备](../双端TLS离线准备.md)。5 个独立新 CA，8 片不同 RSA2048 leaf：PC、ECS 各浏览器一套；native-sync ECS server/PC client；admit-pc PC server/ECS client；admit-cloud ECS server/PC client。QQ checkpoint 当前实际 #289/#290 调用 FormalDualGate._lane 严格绑定已登记 admit-pc pin，沿用该 lane 的独立端口和业务签名域；不另造伪独立证书，也不改冻结协议。
- 两台主机只在各自已经保护的全新 TLS 目录生成本机运行密钥及固定角色 CSR，分别导出单份只含公开 CSR/指纹的 JSON。角色密钥是运行期 SSL 无交互加载所需的未加密 PEM，仅本机权限保护，与加密 CA/Ed25519 完全独立。ECS cloud 创建明确拒绝 Windows、可识别 WSL；实体主机核验由本人完成。拒未知摘要、覆盖、重复角色/key、链接、不安全私有目录；已确认才生成。
- 控制端一次离线 issue：核对两份独立已验证的公开摘要、CSR 自签名、公钥/角色，展示 lane、期长、精确确认摘要；本人输入确认摘要后才生成 5 把独立加密 CA 及固定 ext 签发。叶 1～365 天，由本人决定，CA 多7天；CA pathlen=0，leaf CA:FALSE、固定 serverAuth/clientAuth 和 localhost/127.0.0.1 SAN，不从 CSR 自报扩展派权。口令隐藏输入，不在参数/环境/输出中出现。仅导出 CA及叶公证书、DER pins、来源 CSR 摘要。
- 各 install-pc/cloud 验公开发行摘要、原本机 CSR、公钥匹配与本机密钥、证书链/角色/SSL context，明确再确认后只在本机角色目录补新公证书并输出 #305 所需 exact 配置片段：target、browser_ca、sync（local_pin/peer_pin）、setup 的 server_lane/client_lane、qq 的 lane/peer_lane、公开 pins；不设置端口、系统证书信任、部署或启动，既有文件不覆盖。若中断保留待核查。
- 只读错误输出限固定安全代码，不泄露 OpenSSL stderr、私钥、口令或实际路径。
- 交付源码 SHA-256：component_tls_workflow304.py = b5446b1cf4938537babcf70bd7597e63cce08a6d4bfae33b0602cb6806050724；#300 后续仅祖先危险权限纳入 GENERIC_ALL 的 component_identity_workflow295.py = 3f7e660555d890a89348a991578fc0a2b1c3cb7afffd44e9a4c0df1e0b4035e2。已向主控报告；无意覆盖 #301 已冻结槽。

## 验证与限制

- Windows、WSL 真合成专项均 2/2（97.530s、3.552s）。涵盖实际全新私有目录与权限、八个不同密钥/CSR、五 CA 离线签发、双端实际放回公开证书，两端浏览器证书 SSL context，真实 native mTLS 接口，错误 lane 实际拒绝，#280 以这次颁发的两组 trust pins 完成双向签名互证；负例验证错误公文 pin、拒确认、目录已存在均不产生新文件/调用。
- 首次 Windows 末项负例夹具重复建立非必要旧式合成库遇文件锁，缩减负例只用必要临时文件后双平台全过，原已知合成残留目录经范围核对清理，未修改真实目录。此轮没有使用真实双端密钥、证书、服务或外部网络，不宣称已经运行现场或变更主机信任。
- 仅测试现有兼容 OpenSSL 的加密/SSL 协议，真实 Windows 已独立验证新版工具与实际 ECS 服务账户、OS ACL/生效流程、隧道/域名和最终用户证据另查。实际证书信任安装/有效期续签/替换必须由本人决定，不可自行扩大权限。

## 断点与下一步

- 主控以稳定两份源码独立装配 #310，先给本人两端 new-pc/cloud 命令分别生成本机 TLS 私钥/公开 CSR；只交换两个公开 bundle，再由本人离线核对、issue 与隐藏 CA 口令；最后分别 install-pc/cloud 只安装公证书并生成配置片段。实际角色资料要留在各自产生的主机，禁止复制整个私有文件夹。若已获第一阶段许可，也不能推导信任安装、冷备、迁移、公网启动或调用任何实际服务许可。
