# 2026-12-23 · 共享 Web 成品候选 #162

状态：已完成

## 任务与基线

- Dot，feat/plan-history，HEAD 9e25e5d。接续 [#157](2026-12-23-157-shared-web-main.md) 四路、保持正式 ECS #149 和原本机 AMF1 身份。

## 改动与决定

- 新 #162 允许清单为 #149 的 125 文件 + 3 个共享前端文件。云 HTML/CSS/live.js/stage.js 和 AMF1 wire 模块归一字节与 #149 完全一致。正式 PC 启动器可显式选候选版本/槽和 legacy UI 代码回退，不自动切换现有配置。
- 首版冻结 `build/product162/e00a159bd6515976/Amadeus-Product162-Code.zip`，SHA-256 `e00a159bd65159769323c41baa40c4a794bf4e312341177c49da1c9d6dc33d9d`，1594476 B，128 文件，Win/WSL 同摘要、空槽旧功能和共享页面 HTTPS/认证/CSS通过。原包及已预解包 `slot162` 保留，但未启用，#161 最终真实角色缓存清理发现按钮 disabled 失配，已交 #160 修补，须建立独立 r2 审核和摘要，不改首版。

## 验证与限制

- #158 Windows/WSL24/24 与旧冻结 #149 云→共享PC真实回环 mTLS 跨槽通过；#159 Node7/7；#160 Node18/18，实际 Core ready、缓存后再次 ready、无外部调用；#161 20 张真实 Edge 对照图、66几何项0px偏差，桌面/手机主舞台像素变动约0.16%/0.408%，正式合成业务测试通过。清理按钮修复人工可信浏览器复验待完成，整仓回归运行中。

## 断点与下一步

- 16:29 用户允许实际切换。#160 修复 cache clear 的 disabled 状态，18/18，#161 最终实际 Edge 真 Core 初次加载、明确记住、私密卸载、同名重登真实 Core ready、清除后缓存记录=0、再登录无角色请求均通过，外部请求0脚本异常0。截图仅空业务库、无私人角色画面。初版不变；r2 `deploy/product162/review162-r2.json` 新独立冻结 `build/product162/031ac0b65ca8a585/Amadeus-Product162-Code.zip` SHA `031ac0b65ca8a585ab82faf8c520c0750e5c7c68d8859a5b0e1635ce0be2d83c`，1594978 B，128 payload文件，content SHA `d42086d20819b3a0a1a155b088d0f1a321209811f11c2baa6988a86f6d01b239`，Win/WSL双平台同摘要且真实空槽 HTTPS 验收通过。
- Windows 全仓 1385 项，1325通过、60环境跳过、0失败，402.456s。全仓起跑在 r2 缓存按钮小修前，最终 r2 修正另行通过 #160 Node18/18、#161 Edge 真缓存清除、Win/WSL 冻结空槽复验。
- 本机日用 #149 退出后发现原专用 SSH 隧道孤儿，以已核对父子 PID/专用身份/唯一端口后仅停止它。启动器新增 Windows Job Object KILL_ON_JOB_CLOSE，确保终端突然关闭时仅自身 SSH 子进程随父关闭；隔离测试的子进程验证通过。未修改已冻结 r2 ZIP。
- 正式 PC `backup-162-r2-20261223T163342` 在账号专用 ACL 内冷备旧状态三文件，逐散列与全部三 SQLite integrity_check、各 application_id 和数据库持有确认。添加 INSPECTION_ONLY 禁止从冷备直接开启；保留旧状态和代码。仅更新本机 pc-config.json `product=162` 原子选择 `slot162-r2`，新版本已校验、真实配对 `received=38/local_head=2/pending=0/synced`，原身份/凭据未变，ECS不改。16:34 左右已打开新日用交互窗口，等待用户自行设置口令和网页体验，不访问真实对话正文。回退：停止本机程序，恢复产品指针149或显式 --product 149，保持同一最新 state；不要恢复冷备覆盖新数据。
