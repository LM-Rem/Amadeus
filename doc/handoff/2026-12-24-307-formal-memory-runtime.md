# #307 真实可选正式记忆运行装配

状态：已完成

代码候选、合成正式入口已验；未上线、未签发真实授权，不调用真实模型。

## 任务与基线

- 承接 #211、#214、#253/#261/#265/#268/#274/#275，正式入口 #282/#288/#305。开工已核对 AGENTS、README、交接索引及关联记录。其他分支工作不回退。
- #307 完成后 operator_entry.py 的编辑窗口交 #308，再交 #309，三路复用同一个 AuthorizedDaily、store、index、idle slot。#305 正式操作模板仍为保守默认，无签权不启用。

## 改动与决定

- `amadeus/web_component_formal_memory307.py`：正式 PC 本地已签配置中的 memory flags，额外需要明确的独立 owner Ed25519 授权。授权绑定已有 #280 boot、pair/epoch、PC config SHA、owner、过期时间、模型名及实际 resident GGUF digest；固定 OS 控制目录 `memory-grant-307.json`，读前核对受信目录及管理员所有权。默认关闭时不读取这个文件或启动模型。权重通过已装载的 `LoopbackModel`（或已审 ComponentPresentedLoopbackModel）fresh tags/ps/show 证明，名字固定 `gemma4:12b-it-q4_K_M`。绝不自动启动、下载、加载其他模型或切换 API。
- `capabilities.memory.summary=true`：仅在明确附加授权后才沿用 #253 实际离窗、相邻成功窗口原文位置摘录，主答先提交返回；复用 #261 单共享推理槽，前台抢占、队列最多一、取消协作与无失败重试。**不是自动生成人格事实**。已存在且有效的来源摘录仍依原生引用规则复核。
- `semantic=true`：复用 #265 持久 int8 语义投影与 #275 完整原始组优先预算，固定 `qwen3-embedding:0.6b`、1024维、CPU、指定权重摘要及 127.0.0.1 固定协议。只索引普通用户原话和日程，不索引助手说法、私密内容或原料未知记录。维护许可另字段 `embedding.maintenance=true`，依 #274 仅在实际普通主答后空闲 incremental，单次最多16批×8；关闭维护仍可使用合法已有缓存，没有 startup 自动补库、retry 或下载。派生投影不参与跨端原生事实复制；#308 单独处理已授权的跨端检索。原生撤回、日程旧版本与同步撤回继续走 WitnessBoundStore 的既有删除与投影源复核。
- `planner=true` 另独立选择，沿用 #195/#198/#253 的直接本机限额当前轮查询/候选提议；不等于 owner 已承认模型提议或长期记忆事实，也不等于空闲压缩。未明确允许额外前台规划调用时必须保持 false。ComponentLifetime（源依赖、确认权与动态强度）仍是同一 Daily 自带的内核，不另起 Agent、库或服务。
- `token_meter=false`：保留 #211/#268 已有保守 UTF-8 动态预算 4096、384输出预留，超长时优先必需人格与当前输入，完整原话不裁成误导残句。正式代码槽目前没有已核验的 tokenizer/GGUF/模板兼容证明及受信 native 库，因此把 token_meter=true 当未满足的要求拒绝，**不冒充真实 token 精计量**。不从真实 Ollama 权重读取整个模型。
- 普通额外 memory 运行检查签权和到期；一个无模型操作的短周期权限检查器在签权文件删除/变化/到期时将本进程永久撤权，取消共享空闲及进行中的请求，清语义派生投影，拒绝后续普通模型问答；恢复旧文件不能自动重新授权。退出回收线程。基础授权与原生删除、查看、logout 不因为这个附加授权的撤销而被授予新权限。私密不调用此投影；本正式小入口未开放私密 URL，伪造请求仍拒绝。
- `tools/component_memory_grant307.py` 离线准备、检查、精确摘要 owner 签发；签名域和普通 boot-grant 隔离，不能跨用。真实使用需要独立 owner 批准。

## 真实配置与签权接口（本轮未执行）

正式 PC config 预先把期望 flags 写入、冻结相应 #280 config digest；如果目前 boot 已签的是全 false，不能直接改配置让旧签名继续通过，必须先按既有可信准备/签发流程。推荐先保持 planner 与 token_meter false（须逐项批准）。

选择文件只包含如下字段（示意，摘要/时刻必须真实逐项复核；不从聊天读取密钥，不调用模型获取）：

```json
{
  "weights": "<reviewed resident Gemma GGUF sha256>",
  "embedding": {
    "model": "qwen3-embedding:0.6b",
    "digest": "<reviewed resident embedding sha256>",
    "dimension": 1024,
    "cpu": true,
    "maintenance": true,
    "source_scope": "ordinary-user-agenda-only"
  },
  "from_ms": 0,
  "until_ms": 0
}
```

semantic=false 时 embedding=null；maintenance=false 则明确不做历史自动补建。实际 from/until 必须位于现行 boot grant 之内且当前有效。用户私密历史、付费及云推理均不在此 scope。

仅由 owner 在独立可信离线环境（与被签服务隔离）操作：

```text
python -B -m tools.component_memory_grant307 prepare --config <approved-pc-config> --choice <choice-file> --root-public <root-public> --root-pin <independent-root-pin> --enrollment <signed-enrollment> --boot-grant <signed-boot-grant> --openssl <approved-openssl> --openssl-sha256 <reviewed-openssl-hash> --out-new <proposal>
python -B -m tools.component_memory_grant307 inspect --proposal <proposal>
python -B -m tools.component_memory_grant307 sign --proposal <proposal> --owner-directory <owner-private-offline-directory> --confirm-sha256 <exact-owner-approved-confirmation> --root-public <root-public> --root-pin <independent-root-pin> --enrollment <signed-enrollment> --boot-grant <signed-boot-grant> --openssl <approved-openssl> --openssl-sha256 <reviewed-openssl-hash> --out-new <signed-grant>
```

只发布签名 JSON 到正式 PC 已受信 OS 控制根中的 `memory-grant-307.json`，管理员控制、防服务改写；绝不传 owner/root 私钥。按既有已授权启动入口操作；#308/#309 需要各自额外独立权限。审计到撤权应安全停当前实例，并核对仍然合法的签权重启，不允许回退到绕门禁的预览服务。签权、模型启动、正式部署均为后续用户批准步骤。

## 验证与限制

- 新增 `tests/test_web_component_formal_memory307.py`，Windows/WSL 各3/3。使用真实临时 #280 owner 签名、双端新原生 store、mTLS peer gate、正式 internal_browser 和随机本机端口的合成 Gemma/Qwen 协议。禁止连接真实 11434。覆盖配置/节点/模型/签名篡改、精确 GGUF pin、无附加权限默认不读固定文件、不启动模型、正式同-store/同-slot 挂载、普通答复后 CPU embedding 的 num_gpu=0、在途空闲嵌入被撤权取消并无向量落盘、签权文件移除再放回仍拒、无新模型请求。
- 与 #253/#261/#265/#268/#274/#275 合并回归 Windows 51/51、WSL 51/51（包含上述3项，不相加）。不重复宣称实际模型质量/延迟，本轮真实模型/API/付费请求均为 0。
- 未真实检查用户模型权重、Windows 安装 ACL、签发生产凭据或执行生产切换，也未打开高权限入口；#308/#309 联合验收必须区分已独立证明和未实际激活部分。本轮不宣称跨端完整长期记忆或真实语义质量。

## 断点与下一步

纳入冻结新版，#308/#309 与 #306 共同做实际代码槽集成合成验收。正式 PC 当前模型摘要、额外 owner 权限、用户原话历史索引决定、可信配置及真实新服务仍需明确授权。