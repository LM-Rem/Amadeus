# 2026-12-25 — #333 双槽安装严格审查

状态：已完成

## 任务与基线
- 根代理委派正式双槽前向升级的独立安装配置审核 helper；只修改仓库源码与合成测试。基于 #282 固定安装 pin、#332 同身份前向转换核心及现有 evidence。
- 未操作真实安装目录、业务数据、身份、密钥或任何服务。

## 改动与决定
- 新增 amadeus/web_component_release_install333.py 的 review_install_pair：以实际 #282 pin 绑定的配置、安装原始字节摘要、精确旧新版独立 slot attestation 为输入；逐对象规范化比较，白名单只准 release artifact/SHA、activation.record、新 enrollment 路径。归档和 code slot 必须不同，新配置和签发 grant 路径必须不同；内容有变的安装文件不得覆盖旧路径。
- 根 pin、业务 state/floor/witness、既有同步与 TLS、身份目录、OpenSSL、所有端口和能力、旧数据退休、QQ 保持策略、冷审核/选源/转换均不变。原冷审核文件重读内容匹配并用既有 evidence 函数复核选源及转换文件摘要。
- 返回六个旧新 release/config/evidence 摘要及两份完整 pin canonical 摘要和 bootstrap_changed 标记。旧 native evidence 不绑定 bootstrap launcher 哈希；必须由独立受保护 selector 和显式 owner 签署完整新旧 pin 摘要额外绑定，同一请求/归档/回执。不把 helper 结果当启动授权。
- 新增 tests/test_web_component_release_install333.py。接口已同步其他 #333 host、selector、签署代理。

## 验证与限制
- Windows 5/5 (2.950s)，WSL Ubuntu 26.04 5/5 (0.030s)，纯合成临时元数据。覆盖正常 review、bootstrap 绑定差异、未批准能力/端口/业务/身份/证书路径或摘要变化、原始 bytes mismatch/重复 JSON、错归档 attest、旧新槽重用、旧 grant 重用、冷审核漂移拒绝。
- 没有读取真实生产 pin、凭据或数据库；没有修改 #332 冻结归档、配置、真实运行状态、系统信任或正式服务；未实际切换。实际 signed enrollment/authorization 及双槽 ACL 验证由受保护 host/selector 工序承担。

## 断点与下一步
- 此模块完成；等待根代理协调 #333 host capture/apply、owner 签署和可信 selector 联合合成验收，后续正式操作另行授权。
