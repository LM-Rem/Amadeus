# 2026-12-22 · 独立主机候选可复现制品

状态：已完成

## 任务与基线

- Dot 子代理，feat/plan-history@ba7fe80，保留现场已有 47 项改动。[第五阶段实机验收指南](../第五阶段实机验收指南.md)为边界，承接[候选服务入口](2026-12-22-32-web-host-runtime.md)。
- 只做离线代码候选 ZIP 与预检，未部署或修改正式配置，不下载、不用真实数据，不建常驻服务，不提交。

## 改动与决定

- [构建器](../../tools/build_web_host_candidate.py)从固定白名单收 34 个运行源码，生成 ZIP、SHA-256 边车、内部带各文件大小和散列的 MANIFEST.json。默认输出到忽略的 build/web-host-candidate/<文件清单指纹>/，不覆盖；固定 ZIP 属性、次序、时间及 LF 行尾，不包含任何真实数据库、密钥、证书、个人资料、音频、模型或 Live2D 资源。普通 Python 源码可含可选适配器，但候选入口强制只提供合成回环。
- `python -B -X utf8 tools/build_web_host_candidate.py build`；设置 `--out` 可以指定已有目录下一个尚不存在的 ZIP 文件。预检：`python -B -X utf8 tools/build_web_host_candidate.py check <ZIP> --sha256 <独立记录摘要> [--extract <新目录>]`。拒绝未列文件、链接、额外数据或不同清单；仅在 ZIP 完整核验后提到新的空目录。不应用目标环境配置、不会自动运行候选。
- 封存制品：`build/web-host-candidate/3a653a65d82e85bd/Amadeus-Web-Host-Candidate.zip`（477313 字节），SHA-256 为 `16459ab019ceee6ec77906dfab3c32eeffa742a7d6d90db02b06855b47acd714`；旁边有 .zip.sha256，核验完整性仍以独立记录摘要为准。源码比对使用清单摘要，不用 HEAD 代替未提交内容指纹。初版制品保留但不要用旧散列验收。

## 验证与限制

- Windows `python -B -X utf8 -m unittest discover -s tests -p test_web_host_candidate.py -v`，7/7 通过，含真实 NTFS 软硬链接与目录重定向拒绝、目录外内容不纳包、默认输出、临时目标不覆盖、摘要和成员类型、行尾/时标重复构建。Windows 正式构建及显式 SHA 预检成功。
- 同一制品在已安装 Ubuntu 26.04/WSL（Python 3.14.4）重新核对 ZIP 和其中 34 个源码散列，提取到独立 Linux 临时目录。从包内启动标准候选入口，用现有 OpenSSL 生成临时回环证书并进行严格信任校验；HTTPS 未登录拒绝、登录、合成日程和聊天、停止及重启后原记录一致均通过。另在 WSL 的空临时目录独立重建 ZIP，SHA 和字节数完全一致。检查及临时数据、临时进程均已清理。WSL 的 localhost 代理提示不影响本轮，整个测试未使用代理或外网。
- 这是同一台电脑上的候选预验，不是独立主机、真实公网或移动网。无对外监听配置、云语音、实体手机、真实资料迁移和生产备份声明。正式网络、证书及运行权限须独立验收。

## 断点与下一步

- 给主控统一登记索引和发布结果。使用上面最后摘要的 ZIP，具体运行入口、独立库和证书指引见候选服务交接；恢复检查器从仓库独立运行，不改变封存包白名单。
