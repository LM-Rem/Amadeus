# #311 同一 Web+QQ 运行时手动云文字

状态：已完成

## 任务与基线

- 承接 #286 独立 Web 付费账本、逐次核对，#293 同一 Web/QQ/PC shared hub、#305 正式编排以及 #307～#309 运行装配。现有签权保持各自范围，未读取真实历史、密钥或账户，不启动真实模型、不调用真实 API、不改真实服务。

## 改动与决定

- `amadeus/web_component_shared_paid311.py`：复用 #286 FormalPaidText、WebTextLedger、原 owner Session/Origin/CSRF、正式双端 admission gate 和同一个云端 native store。付费路径独立于 QQ、Web-to-PC grant，不安装第二个 bridge hub，不从 QQ 借每日16次或旧无限额 Web 预算。原生 QQ worker 的 bearer endpoint 原样转交给现有唯一 broker；没有任何 QQ 自动收费路径被此功能启用。
- `amadeus/web_component_shared_pc293.py`：Web、QQ、Web付费三方权限分别复核。既有 OS 固定 web-routes-286.json 内 paid_grant_sha256、budget_path、secret_path 完全 null 时不探测付费 grant、账本、秘密或网络。显式配置但证据不足则不装付费 mount，Web-PC 与 QQ 独立处理；运行中变更付费 grant 或其专用配置会永久撤销本进程付费许可，不撤销另两路。变更 PC grant 同样不自动撤掉独立签发的 paid 权限；会话 epoch 切换时仍须重新开启逐次核对。秘密只在已确认并发起受控请求时读；固定 key 摘要、https CA、签发 provider/model、请求次数预算与原账本硬门禁保持。
- `amadeus/web_component_formal_web_routes.py`：旧已签 review:each-current-turn 仍严格要求受认证的 PC **明确离线**；静默、从未连接、超时都不当作离线。只有额外明确签署 **each-current-turn-when-unavailable** 且走 #311 独立手动通道时，允许电脑状态未知情况下逐次确认。PC 已证在线时两者都拒。旧 #286 独立试验页仍采用严格离线原因。账本绑定整份原始 signed route，变更 review policy 不能在原账本上冒充旧许可，也不能获得额外预算而不获 owner 审批。
- 正式共享 Web 正常聊天页仅在有效付费签权下显示“电脑不可用时：手动选择云端文字（每次明确收费确认）”。点击进入已有 /formal-web，同一会话。先选择文字，查看固定模型、provider、本轮原文、电脑状态 offline/unknown、历史 0；再明确确认这一笔并发送。打开面板、核对、文字编辑/连接超时/模型不可用都不产生付费 POST。正常浏览中的 PC 路径从不静默 fallback。付费只发自己这一轮文字和既有固定格式提示，不传历史、长期记忆、原日程、音频或图片；不提供云TTS、无重试、不会偷偷改费率。正常回答提交到同一 source-bound native store。
- 撤销 grant/退出账号/换会话/版本修订/PC 已证恢复在线均在既有核对与真实 POST 前重新检查；已发出但结果未知的尝试保留已扣次数、不得重复请求。已获准的单次请求失败不自动换模型。旧双端 gate 未就绪或撤回门禁阻塞时，云付费同样拒绝；它绝不是绕过 #280 封锁的替代服务。

## 用户后续正式步骤（本轮均未执行）

1. 先明确是否授权 **电脑状态未知时手动逐次云文字**，确定专用 provider/model、独立每日/月请求总额，以及允许的用量延续/回收方式。过去的 QQ 每日16次不等于 Web 许可；一元月预算或旧无限额也不自动复制。应另外复核已有专用 API Key 保护及费用策略，不创建/读取/展示真实秘密。
2. 复用 `tools/component_routes_grant286.py prepare / inspect / sign / provision-budget`；provider route 既有严格字段不变（host、model、budget UUID、path_sha256、credential_sha256、daily、monthly、review），只在确实获准 unknown 手动付款时将 review 设为 **each-current-turn-when-unavailable**。旧授权继续用原值。准备与签发工具在独立受信 owner 环境操作，真正预算只用新的/已明确同一策略绑定的 Web 专用账本。重新签署策略可能涉及重新核算剩余限额，未经许可不能换账本绕开旧 spending。
3. 管理员将真实独立签权 JSON 安装在已有固定 OS 控制根 `web-paid-grant-286.json`，在 web-routes-286.json 保留 Web-PC 的 pc_grant_sha256，同时填入付费签权文件 SHA、已独立授权现有 Web 专用 budget_path 和 secret_path。三个字段必须同时存在；不配置则保持 null。秘密文件 POSIX 私有，服务 UID 正常可读，非 symlink/hardlink，签发摘要与实际内容一致；root/owner 私钥不提供给服务。既有组合启动命令不变；正常默认仍没有云收费入口。
4. 用户打开日常页面的云文字入口，复核当前原话和电脑状态再单次明确确认。需另获明确真实验收权限后才做实际一次 API 请求。若 paid 撤权，保留原账本（不能删），移走/失效其专用签权，不动 QQ、Web PC 签权和原数据库。

## 验证与限制

- `tests/test_web_component_shared_paid311.py` 使用真实临时签名、原 #281 合成冷备、正式 #280 mTLS gate、#290 已签安装和唯一 #293 web/QQ runtime、真实内部HTTPS及独立 SQLite WebTextLedger；仅 provider 的 HTTPS 传输替换为固定假体，未使用任何真实网络服务、模型或真实 API Key。
- 首轮 Windows 2/2、WSL 2/2。WSL 与原 #286 综合 12/12（含本轮2项）。包含无登录/确认不能付费、新签权 unknown 可逐次核对、旧签权 unknown 仍拒、真实当前请求 body 的 messages 仅2项（固定系统+用户本轮）、一轮至多一次且重放不增费、电脑已证在线拒、认证关机包后方可确认离线、撤掉 paid grant 后拒发且既有共享 worker 与独立 QQ/PC 许可仍然存在。合成测试的 provider 计数不是现实收费；未验证真实 provider 延迟/费用。
- 最终 WSL #286+#311 12/12，再覆盖元数据复核及 PC grant 独立撤销仍保留 paid/QQ，随后 paid 撤销仍不妨碍唯一本机 worker；另 #293 含共享 ASR 的三项 3/3。Windows 增强组一次在临时签权文件读取期间删除撞 WinError32，另一例通过；仅增加合成 fixture 对短暂只读文件句柄的有界释放等待，不改变产品代码；最终 Windows 增强组 2/2（53.475s）。本轮并未解决真实 PC/ECS 同时启动或已失去见证而单端恢复的架构限制。

## 断点与下一步

- 纳入 #312 冻结候选及实际 OS 权限验收；没有任何真实生产批准或改动。Owner 是否允许 Web 未知态付费及独立金额/次数、实际 provider 试用与安装仍是用户的明确决定。