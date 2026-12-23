# 2026-12-23 · 独立电脑主动跟进

状态：已完成

## 任务与基线

- feat/plan-history，HEAD 9e25e5d，接续 #137–143，保留已有未提交工作。
- 以成品为目标；本机隔离合成验证，真实迁移、部署、付费和用户操作均暂缓。

## 改动与决定
- 独立 PC TLS 服务 `web_live_replication.py` 接入原 #117 `LiveProactive`，使用已核验 PC 业务对及同一 AMF1 修订/撤回、水位规则；不新建日程库、不改变复制协议、#142/r2 不动。仅当前节点 UUID 命名标记，旧/外节点文件不导入。登录默认关闭，服务端实际私密 lane 强制关闭及拒绝，即使请求伪称 normal。新增可见前台组件 `clients/replica116/pc_followup148.js` 并在 `index.html/replica.js` 接线；页隐藏、失联、修订、登出等清理来源；没有系统通知或自动外发。见[操作与协议](../电脑工作侧栏.md)。
- 按 #146 约定由本代理给 `replica.js` 接入 getPlaybackReference/prepareTurn 两个小接口，ASR/角色实现归 #146。

## 验证与限制
- Windows `python -B -X utf8 -m unittest -v tests.test_pc_followup148 tests.test_web_live_proactive tests.test_web_live_proactive_http tests.test_pc_offline_dialogue`：22 项中 21 通过、1 个 POSIX 权限检查跳过；WSL 同组 22/22。#148 新增 4/4，两台实际隔离回环服务的 mTLS 修订和撤回、旧 token 失效、普通/私密隔离、单独登录、当日和静默规则、异节点标记拒用均覆盖。
- Windows `node research/clients/pc148_edge_smoke.mjs`：临时可信 SPKI + 独立真实 PC HTTPS + 新 Edge 配置，人工执行日程编辑的前端路径（自动化点击）、关闭时手动查看、明确启用、暂停、明日改期与原定日期、私密强制拒绝、退出私密后关闭、已删除来源清空、登出清空均通过。外网 0、脚本异常 0；未调用真实模型、系统设备、付费 API 或家庭 Wi-Fi。
- `node --test tests/test_pc_followup148_dom.cjs`：3/3，旧修订/隐藏/换人/私密/关闭列表的晚响应均不重新显示。文档检查 548 份/66 决策通过（含其他代理进行中修改）。整仓验证与 #149 候选由主控负责。

## 断点与下一步
- #148 本机候选已完成。后续从独立电脑登录，在普通模式「工作侧栏」可体验；仍需另行批准/实际验证部署、实体设备。当前同一 PC 今日配额和抑制不跨节点，不是全局去重；保留或恢复抑制状态需使用与此 PC identity 和当前进度相符的标记。没有修改真实部署、数据、凭据、Git 暂存或推送。
