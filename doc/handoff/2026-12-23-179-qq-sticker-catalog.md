# 2026-12-23 · QQ 私人表情包管理 #179

状态：已完成

本地合成验收；未部署。

## 任务与基线

- Dot 子代理，feat/plan-history，HEAD b8738aa。读 [#176](2026-12-23-176-qq-daily-main.md) 与 [#175](2026-12-23-175-qq-sticker-field.md)。本人已确认单次合成图片送达，本轮不做线上调用。已检查 Git，保留其他工作。

## 改动与决定

- 独立入口 `python -m tools.qq_stickers179`，支持不带凭据的 `prepare INPUT NEW.png`，以及 `--state DIR --credentials DIR list/add/describe/map/unmap/remove`。代码 `amadeus/qq_catalog_admin.py`；[机主使用说明](../QQ个人表情包.md)。所有来源须手动指定，不扫描素材，中文标签仅供本人管理；模型只看到合规的语义 ID。
- 用现有图片校验器读取固定普通文件并重建像素；普通静态 PNG 无依赖。JPEG 以及调色板/交错等常见静态 PNG 可用已有 Pillow 转换；未经选择不传输。导入生成不可复用文件名，保留原图，原先的 manifest / 固定映射兼容。删除取消相关映射和本地副本，旧共享别名轮换副本，其它设置不变；删除后同 ID 重加不会被旧快照读取。
- 提供 `credentials_lock(credentials_dir)`，Win 字节锁 / POSIX flock；与 #176 协调共用，锁保护读到写的完整配置事务；状态另外持锁。私有目录/文件、原子替换与 fsync；不改自动媒体/主动/云调用/语音授权，不读取 AppSecret。

## 验证与限制

- 最终 Windows `python -B -X utf8 -m unittest discover -s tests -p test_qq_catalog179.py -q`：15/15 通过；同命令 WSL Ubuntu（TMPDIR=/tmp，python3）：14 通过，1 项因可选 Pillow 未安装跳过，0 失败。Windows 实测两种可选图片场景：JPEG 去 EXIF、透明调色板 PNG。两端均测跨进程争锁、换代/共享引用、断点续撤、发布中断不留孤图、32 库存 / 10 固定映射上限、硬/软链接与超限/动画拒绝、合成元数据剥离、无账号清洗及原文件保留。
- `python -B -X utf8 tools/check_docs.py`：本次在并行工作区检查 587 份、66 项决定、链接及 JSON 正常。全仓回归和候选冻结由 #176 统一执行；本轮未调用任何实际模型/QQ/ECS 或查看机主素材、传文件、安装依赖。

## 断点与下一步

- 本机实装及专项验收完成，已向 #176 报告接口与范围；未提交或推送。下一位在正式部署获准后可先列空库，再选一张明确批准的个人图像试导。生产启用、更新、重启和实发另行授权。
- 批量文件跨目录不是单一事务；中途停电可能遗留未被索引的干净临时图，不会被枚举或发送；撤回中断可用原 ID 重试。受控重启后新工作集才整体生效，不能收回已在途或已送达的图片。
