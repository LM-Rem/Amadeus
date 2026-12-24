# 正式 QQ 可选媒体、主动跟进与独立云额度配置

该入口与 [双端正式QQ文字入口](双端正式QQ文字入口.md) 同一个已配对 QQ 账号、同一个 native runtime、原四账本派生的唯一 active 权威以及 #289 PC 持久 checkpoint。**只做成品候选、没有替机主启动任何真实QQ或收费。** 不要在用户批准原QQ迁移、旧 writer 退役、独立 PC/云签权、固定网络权限和真实功能恢复以前使用正式命令。默认 `run-internal-qq` / `run-internal-web-qq` 为原文字入口，不探查下列文件。

## 机主分别审核

- 媒体/个人跟进：独立 `amadeus-qq-independent-functional-grant-v1`、`scope="local-media-followup"`，绑定同一次 QQ owner grant 整个已签封装 SHA（`qq_grant=auth.digest(qq_owner_envelope)`）、独立批准 UUID 和位于原QQ时间窗内的开始/截止时间。显式 `voice` 为固定 local PC 已认可声线名或 null，`stickers` 为 null 或 `{"root":<原私有 qq-stickers 的绝对路径>,"files":{<逻辑ID>:<清洁PNG/JPEG SHA-256>}}`。`auto_media,proactive,followup` 为各自明确布尔值，followup 须 proactive。读取现存授权图片，可信本地操作员使用 `catalog_manifest(StickerCatalog(...))` 生成并核对；不把任何图片、正文或密钥上传/贴到聊天。正式原私有 QQ config 仍必须明确允许该项，原 `stickers.json` 私有白名单和文件 bytes 变化使其失效。语音必须是原固定 worker 已签允许的本地声线、同一个 `ComponentVoiceHub`，现有本地 SILK 编码器缺失就不启用本项，绝不偷偷调用云 TTS。
- 自动媒体由本轮现有本地模型一次回答提出逻辑ID、语音允许位，文字固定 seq1，短日语声段和私人图片按旧协议 seq2/3，核对实际已提交来源、权重、角色、图像和 owner 权限，上传不等于送达，不重播已处理消息。明确 `/voice <问题>`、`/sticker <ID> <问题>` 亦沿用现成规则。QQ 自己的撤权取消当前有风险的回复或媒体，不触碰普通 Web 会话；后续普通 QQ 文字仍在原文字授权下可用。
- 主动与个人跟进使用原 `QQProactiveOutbox`，旧 owner、旧 attempted/sent/uncertain、当日已用不重置；UTC+8 **每天16次尝试**、全天开放无夜间时段或4h冷却，保留过去30分钟最近活动避免打扰。旧配置必须已有 `allow_proactive/proactive_extended`，个人跟进需已有 `proactive_memory`；旧 outbox 若未开启，不因装配而开启。仅原已审核的当前有据日程、明确用户跟进或符合已有来源资格的承诺；没有猜测主题或新旧助手无来源原话直接主动复活。显式用户原格式 `QQ跟进｜兴趣｜标签｜2026-12-25｜准备事项`（或 经历/约定）和 `QQ取消跟进｜标签`，不自动迁移旧源外发授权。QQ Gateway READY 且无优先入站时每60秒最多一个有据跟进 tick；不可达/撤权时关闭，不额外调用模型作无根据的主动编排。
- 云文字是**另一次**签权，同一格式但 `scope="current-text-cloud-only"`，绑定同一 QQ grant digest、独立批准 UUID/有效期、旧 QQ 持久 budget 原精确 `model,host,path`、`fallback` 布尔（只在可信工人明确关闭时作为自动离线选择，未知/超时不自动fallback）、`credential_file` 明确受保护专用 API Key 文件绝对路径和 `credential_sha256`（去掉外围空白的ASCII Key SHA-256）。不得自动借旧用户授权打开真实API；授权前云 grant 必须不安装。实际旧 cfg.cloud_daily 必须已给定、旧单独上限16且未撤；只发当前这轮原话+固定静态规则，**没有 QQ 历史/RAG/角色数据库/图像/语音**，精确旧 model 不自动换 successor，先持久扣次再 POST、失败/未知不退回或重试。回合中撤权/旧 key hash 不一致不POST，Web cloud预算完全独立。
- 旧16次云文字额度和主动16次是原本两本不同账，主动发送目前是来源授权的确定性跟进，不新增收费分类/自由闲聊。完整云端故障回退限制仍按本人双域选择（同时整机回退、离线未观测范围），不宣称更多。

## 使用固定管理员安装根的显式入口

先准备本机或服务器已获授权的独立 QQ feature proposal，使用新增离线工具 `python -B -X utf8 -m tools.component_qq_feature_grant294 --help`，其 inspect/sign 参数与 #290 签权工具相同，并额外指定 `--qq-owner-grant <原独立QQ owner grant文件>`。在 owner 私密环境本地检查 inspect 提案完整范围和 confirm SHA，明确授权后才 sign；不输出真实密钥、不调用API、不覆盖既有签名。真实云 scope 另出单独 proposal 和批准，不包含媒体或主动开关，不得与 feature 混成一个默认授权。

仅在云端固定管理员根准备，文件必须符合 #282 ACL/所有权规范：

|名称|用途|
|---|---|
|qq-feature-grant-294.json|独立已签 local-media-followup grant|
|qq-cloud-grant-294.json|仅另行实际批准云付费后才有的独立 grant|
|qq-features-294.json|管理员安装 manifest，exact 下列字段和文件原始 SHA-256|

```json
{
  "format": "amadeus-operator-qq-features-294-v1",
  "feature_grant_sha256": "<独立媒体/跟进签权文件原始SHA256>",
  "cloud_grant_sha256": null
}
```

cloud 字段平时 null；未许可更改前不得填实际摘要。只有明确 `run-internal-qq-features` 或 `run-internal-web-qq-features` 启动模式使用可选功能安装器；两端与原文字相同的原生/QQ checkpoint 和 worker，PC端不读 QQ/云 Key。云端启动检查未找到/不合法的独立签权就拒绝可选入口（原默认文字入口完全不读）。feature 文件/原配置/目录变化锁定该可选许可，后续文字按原独立QQ许可继续；独立云 grant 文件撤下则只撤云，媒体/主动可继续。恢复任何授权须新的可信操作员核对；安装文件本身不能绕过 owner 签名。

真实首次部署、配对、现场验收与收费使用必须等待机主下一次明确许可。此阶段完整验收仅为两份临时合成冷备、同桥接协议、fake Tencent、fake Ollama、合成静音 PCM/SILK假封包及假 HTTPS cloud。服务器真实 SILK 依赖/worker声线与手机 QQ 的实际听感、表情送达仍待批准后的实体确认。
