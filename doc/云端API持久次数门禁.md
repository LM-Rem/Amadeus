# 云语音与文字：持久请求次数门禁

这个门禁用于单人独立服务器，不购买服务、不访问供应商。它只解决一件事：服务重启、多个工作进程并行或文字与语音共用时，已放行的尝试不能因为新建后端对象就重新获得次数。它是可选宿主组件，**已有预览命令不会自动接线**，不能把旧入口的进程内限额当成这里的保障。

## 账本与开关

由运维者在私有、持久的本机磁盘目录一次性创建账本。不要放临时目录、网络共享或同步盘，不和业务 SQLite 合用；Unix 目录应仅服务身份可写，Windows 设置等效 ACL。下方路径和数字只是离线演练示例，不代表用户预算或 API 授权。

```sh
python -B -m amadeus.web_cloud_budget init --ledger /private/local/path/attempts.sqlite3 --daily 5 --monthly 30
python -B -m amadeus.web_cloud_budget status --ledger /private/local/path/attempts.sqlite3
```

首次创建拒绝覆盖；运行阶段只打开已有账本，不自动初始化、修复或切换到内存。状态只含日期、日/月上限、已预留的文字与语音次数及剩余额度。没有密钥、提示词、角色素材、账号、语音内容、请求 ID 或账单。数据不向浏览器或其他设备同步。固定 UTC+8 自然日与自然月；事务内读取日期，不因主机时区不同产生双重额度。若日期早于最后写入的日期，拒绝继续。

## 集成契约

```python
from amadeus.web_cloud_budget import RequestBudget, BudgetedTextBackend, BudgetedTTSBackend

ledger = RequestBudget(absolute_operator_owned_path)  # 没有 init 回退
text_backend = BudgetedTextBackend(budget=ledger, **explicit_text_config)
tts_backend = BudgetedTTSBackend(budget=ledger, **explicit_speech_config)
# 在明确选择云 API 的服务分支中传给 make_server(..., text_api=text_backend, tts_api=tts_backend)。
```

若宿主已构造本次明确选择的供应商对象，推荐改用 `wrap_text_backend(backend, ledger)` 和 `wrap_tts_backend(backend, ledger)`。包装器沿用原实例的供应商协议、剩余进程内额度与并发槽；重复包装或类型不对一律拒绝。专用供应商子类无须重新实例化。

原有 API 地址、启用、请求上限、服务端密钥及语音配置仍须明确授权；文中的配置是程序变量，不是示例密钥。供应商特定后端可以通过 `class MyGuardedTTS(SpeechBudgetGate, MyTTSBackend)` 复用相同门禁，前提是原后端每次 `synthesize` 不自动重试，且所有供应商请求均经过该方法。基类 `from_env` 不注入账本；使用有 `budget=` 参数的构造路径，不要在构造失败后退回无门禁后端。

- **计量单位是一次尝试**：一条文本生成一次，一次逐段语音合成调用一次。文字和语音合计受同一组日、月限额约束。未调用后端的查看状态不扣次数。不修改已领取的任务或已下发的音频票据。
- 后端被调用前，先在 SQLite 写事务里校验两重限额、加计数并提交。失败、超时、中途取消、进程崩溃都不退款，不自动重试。进入时就取消的请求不扣；提交后原适配器再因参数、繁忙或网络错误拒绝，仍保留这一次。这是保守预留，不代表供应商也一定计费。
- 任一账本不可用、数据库身份不符或写入失败时均不进入供应商适配器。合法服务重启、同机多进程会继续使用同一绝对路径；时间来源为可信操作系统时钟。
- **不是金额硬上限**。调用次数不能换算实际币种；模型、token、字符、重试策略由相应适配器与供应商决定。部署前应另设供应商硬限额/停用付费、使用专用密钥，以及模型输出和语音片段长度限制。主机计费、供应商后台继续处理、其他程序使用同一密钥均不受此门禁约束。
- 不支持跨地域/多机共享同一预算。恢复旧快照、替换文件、管理员改表、主机时钟错误前跳、换主机或重建账本会使计数可信度丧失；应停用真实调用，先核对供应商用量，再由运维者决定恢复。不可把新账本创建写进自动启动脚本。配额和业务库分别管理、分别备份，不能因为回滚业务库同时回滚账本。

## 离线验收

`python -B -X utf8 -m unittest tests.test_web_cloud_budget -v`：临时账本、三进程竞争、自然日/月边界、失败后不可重领、数据库错用/缺失/被锁拒绝，以及原回环网页入口的合成文字生成和日语语音票据。此测试不接触真实供应商或真实密钥，也不变更防火墙、DNS 或 ECS。
