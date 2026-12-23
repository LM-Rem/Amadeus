# 2026-12-23 · QQ 单次表情包实机 #175

状态：已完成

## 任务与基线

- Dot，feat/plan-history，接续 [#174](2026-12-23-174-qq-proactive-field.md)，保留已有未提交改动。
- 用户明确批准向已绑定本人 QQ 发送一次无版权角色的临时测试笑脸；原生产表情映射、主动行为开关、日程和记忆不改，不调用付费模型。

## 改动与决定

- 独立一次性测试目录，生成合成 PNG 后经实际 StickerCatalog 白名单、富媒体上传及发送。发送独占标记防重复，正式运维不变。

## 验证与限制

- ECS 双服务 active、真实 QQ READY；独立短命 systemd 单元，原固定 QQ IP/TLS 与 hosts/NSS 保持。隔离目录 `/var/lib/amadeus-qq175-probe`，独占 0600 marker。合成128×128笑脸 PNG 通过 StickerCatalog 和 build_media 变为874B安全附件，实际单聊 `/files` HTTP 200 uploaded true、`/messages` HTTP 200 sent true；各1次，无重试，正式 QQ 配置逐值一致（表情映射空、主动/云 API 均关闭）。未读取或使用版权角色素材、真实记忆或调用模型。

## 断点与下一步

- 实际仅一次发送，已获成功回执；19:02 用户确认 QQ 收到黄色笑脸，实机图片发送通过。之后推进自动媒体意图及用户素材管理。
