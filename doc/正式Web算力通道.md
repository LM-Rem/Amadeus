# 正式 Web：电脑桥接与逐次云文字

普通 `run-internal` 不读取这些资料，也不会调用模型或收费 API。这里是**单独授权的可选入口**。本轮只在合成数据上验证，下面不是已部署记录。先完成 #282 的代码槽校验、机主根登记和双域运行授权。不要把私钥、API Key 或桥接 token 粘进项目、聊天或命令行。

## 机主实际核对什么

|通道|须明确核对|不会自动授权|
|---|---|---|
|配对电脑|接收方是本人的已配对电脑；模型、当前权重 SHA-256、专用桥接 token 摘要、允许的音色；允许**普通**上下文送往该电脑|私密会话、其他电脑、视觉、ASR、QQ、付费回退|
|云文字|专用 Key 摘要、单一供应商主机与模型、新账本的绝对路径摘要和日/月**请求次数**；每次确认只发送所示当前文字|历史、RAG、图片、语音、后台自动收费；默认没有授权|

两种授权分开签；只用电脑时云端项全为 null，不需要 Key。电脑的 `worker` 可为已知的 32 位小写十六进制进程标识，或者明确选 `pin-first-authenticated-session`：先核验专用 bearer 及权重，再将当前登录绑定到出现的第一个合资格进程。本次登录不会把任务交给替换进程。原 PCBridge 自身每次启动会生成新进程 ID；换进程后在页面关闭并重新开启通道即可，不复用旧的请求或播放句柄。桥接端仍需验证所有者已配置的服务证书和地址。

## 离线准备（不启用、不拨外网）

以下占位符只代表本人的绝对文件位置；各 `--out-new` 必须是不存在的新文件。准备和签字机器必须使用核对过的代码与 OpenSSL。命令中的 `$COMMON` 代表 `--root-public <根公钥JSON> --root-pin <另行核对的根指纹> --enrollment <根签登记> --boot-grant <当前启动授权> --openssl <可信程序> --openssl-sha256 <程序摘要>` 这些独立参数，而不是一个字符串。

1. 选择一个通道，准备只含非机密元数据的 `route.json`。PC 形状为 `{model,weights,worker,voice,token_sha256}`（voice 可为 null）；云文字为 `{host,model,budget,path_sha256,credential_sha256,daily,monthly,review}`。其中 `budget` 是新 Web 账本的 UUID，`path_sha256` 为**主机本地**规范绝对路径文本的 UTF-8 SHA-256，`credential_sha256` 为专用密钥原始 ASCII 文本的 SHA-256（不含换行），`review` 固定 `each-current-turn`。不要录入明文凭据。新预算不可借 QQ 16 次，计数也不是金额硬上限。
2. 各通道分别执行：

```sh
python -B -m tools.component_routes_grant286 prepare $COMMON --scope <ordinary-web-to-owner-pc或ordinary-web-current-only-paid-text> --route-file <route.json> --from-ms <起始Unix毫秒> --until-ms <到期Unix毫秒> --out-new <proposal.json>
python -B -m tools.component_routes_grant286 inspect --proposal <proposal.json>
python -B -m tools.component_routes_grant286 sign $COMMON --proposal <proposal.json> --owner-directory <本人加密身份目录> --confirm-sha256 <逐项核对后确认的摘要> --out-new <signed.json>
```

3. **只在明确同意新 Web 次数预算时**，在账本所属主机的专用私有目录执行一次：

```sh
python -B -m tools.component_routes_grant286 provision-budget $COMMON --signed-route <云文字signed.json> --new-budget-path <所签绝对路径> --confirm-sha256 <同一签批摘要>
```

不会新建已存在的账本，也不会发请求。缺失原账本时不要重新开户来恢复额度；先保留现场并核查原账本和供应商记录。

## 可选安装和使用

管理员将已签通道文件安装在 #282 的固定控制根（Linux `/etc/amadeus-control282`），只使用 `web-pc-grant-286.json`、`web-paid-grant-286.json` 这两个名字；不启用的那份不用准备。另放 `web-routes-286.json`，格式如下（示意，不可直接使用）：

```json
{"format":"amadeus-formal-web-mount-v1","pc_grant_sha256":"已签PC文件的SHA256","paid_grant_sha256":null,"budget_path":null,"secret_path":null}
```

如果单独获准云文字，再填**已签云文字文件**的 SHA、已开户的 Web 预算绝对路径，以及 Linux 专用服务凭据文件的绝对路径。该凭据在真正发送前才读取，同时校验已签摘要；文件及父目录必须无组/其他权限且不是链接。Windows 本轮不从明文文件启用付费凭据。配置文件和已签文件需 OS 管理员所有且普通用户不可写。

仅明确启用时运行已安装的 `python -I -S -B component_control_boot282.py run-internal-web-routes`。这个命令不会开放公网端口、修改反向代理或自动开始收费。普通服务继续使用 `run-internal`。已登录的同一浏览器打开该内部 HTTPS 源的 **`/formal-web`**：开启本次会话，启动配对 PC 的原桥接，选“用电脑回复”或逐句朗读；Esc 停止。云文字是另一条独立路径：必须有可信的 PC 离线证据（例如已认证 PC 的明确退出），并在页面展示目标、模型和当前原文之后，再点“确认发送并计一次云文字请求”。从未看到该 PC、普通轮询超时或模型失败不能自动消费。丢失回执不自动重试，已花尝试不退款。

当前没有从日常首页导流，没有公网入口或已替用户配置的服务；公开边缘转发、实机/声学、实际供应商价格、ECS 费用/长周期备份未在本轮验证。