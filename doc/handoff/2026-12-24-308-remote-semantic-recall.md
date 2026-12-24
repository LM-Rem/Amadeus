# 2026-12-24 · 可信电脑语义召回 #308

状态：已完成

## 任务与基线

- feat/plan-history cb2dc4a，承接 #280/#289 双端签名与固定私有 mTLS、#265/#275 本地语义和证据优先、#307 电脑持久语义正式装配、#305 部署规划。保留已有未提交改动，与 #307 顺次交接正式启动入口后，再将入口编辑权交 #309；未覆盖其他代理文件。
- 云端 2c2g 不加载 Embedding 或新 Agent；在已授权配对及双端普通记录已同步时，借真正电脑原语义投影查找跨语言候选。只允许普通 Web/QQ 已签 PC 路线，准确体现断线或不同步时词法回退，并严格保留本地撤回、角色权限、来源及上下文预算。
- 本轮未读取生产记忆、实际密钥或模型，未运行本机真实 Ollama、SSH、ECS、QQ、付费或任何生产服务。

## 改动与决定

- 新增 [web_component_peer_semantic308.py](../../amadeus/web_component_peer_semantic308.py)。独立机主 grant（已登记签名、pair/epoch/boot binding、独立 approval、渠道、时窗、签署 PC 私有端口与准确 Embedding 指纹）；沿用 #280 PC 方向 mTLS 证书/对端 pin 与真实节点签名，不准公共 HTTP、worker bearer 或代理头访问。challenge 双端 native head/received 和撤回/失效集合摘要对齐后才发送当前普通问题、至多两个检索词、渠道/角色/上限；签名器只签查询摘要，避免当前文字落其签名临时文件。随机一次性短时挑战，篡改原问题及重放确认拒绝。
- PC 实际使用 #307 FormalMemory 已授权的同一个 PersistentSemanticMemory、CPU 0.6B Qwen3 Embedding 和 foreground lane。仅返回最多五个 Ref（含精确来源版本摘要）、有限相似度与状态，不返回文本/向量/历史提示。PC 前后重验签权、native 精确版本、角色、撤回状态；已知没有该角色索引不发查询、不浪费 Embedding。
- 云 RemoteSemanticMemory 只在原 [ComponentEvidenceReply](../../amadeus/web_component_evidence_reply.py) 绑定显式远程 adapter 时工作。普通模型问答在所有原生/会话锁外做一次网络预取，最终短锁内一次性 consume：独立本地词法、native revision/Ref/内容摘要/角色及授权重新核验；依赖冻结、#275 精确/语义候选顺序和 4096/384 原预算继续约束。PC 回答本身不提供权威；远端候选只是有出处的相关性线索。native 变动/退出、双端未对齐、离线、超时、签名或独立授权失效都只回退词法，无公网/云 API/自动下载/重试行为。当前 #307 仅索引用户和日程，助手定向仍词法。
- [Daily](../../amadeus/web_component_daily.py) 回读新增远程 semantic_recall source/state/partial，原普通 Web 状态胶囊显示电脑语义或清楚的词法回退原因；只在显式远程绑定时生成 JS 扩展，默认与私密页面不变。QQ 共享运行时保留 semanticState 等内部元数据，不擅自发诊断消息。
- 实际启动：[operator entry](../../amadeus/web_component_operator_entry.py)、[固定 bootstrap](../../tools/component_control_boot282.py)、InstalledSemanticPeer 与 [独立离线签权工具](../../tools/component_peer_semantic_grant308.py)。两端固定管理员根各自的 semantic-peer-308.json 与相同的 semantic-peer-grant-308.json；原有无后缀启动不扫描。本轮新增显式 run-internal-semantic（PC）、run-internal-qq-semantic、run-internal-web-qq-semantic、run-internal-qq-features-semantic、run-internal-web-qq-features-semantic。云模式必须是原真正共用 PCBridge model，PC 模式必须为实际 #307 memory/overlay 已授权。独立端口不可与其他私有 lanes 冲突，#305 可使用已签同值 19454 回环反向隧道，无公开监听/边缘或安全组变更；安装仍需新的机主批准。两侧 grant 文件严格校验、观察撤回后本进程不自动复启。
- [具体配置、权限与验收步骤](../可信电脑语义召回.md)。

## 验证与限制

- 最终专项 [test_web_component_peer_semantic308.py](../../tests/test_web_component_peer_semantic308.py)：Windows 1/1（71.473s，并行构建环境），WSL Ubuntu 26.04 1/1（3.831s）；真实独立 PC 子解释器与云解释器，各自合成 native 数据、独立加密节点密钥/持久见证/独立 owner grant、真实回环 TLS 和 challenge、FormalMemory307 实际安装及 PersistentSemanticMemory 的正常 CPU 假 Ollama 封装。云使用原真实共享 bridge/native EvidenceReply 的普通 QQ 渠道凭证契约（不连 Tencent），日语问题得到语义候选、同一原生依赖冻结、只有一个普通模型 job；真实 Web 随后的未同步词法回退 show meta 和 JS 提示均验证，普通寒暄不发语义请求，私密/已知无索引角色不向 PC 发请求；篡改问题、重放、签权指纹、端口冲突、native revision 改变、源撤回、两端独立 grant 文件撤回及 PC 停止后的词法回退均验证。网络调用时断言云 gate/store lock 均未持有。PC 子进程实际开启自己的正式 browser＋已签 mTLS endpoint，再只停止自己，双平台退出码0。
- 前一轮同专项与 #238 原 bridge 四项合测，Windows 5/5（17.099s），WSL 5/5（3.812s）。此后仅增加已知无该角色索引提前退避及 QQ 渠道验证，最终专项已复测。
- 原 #265 本地语义、#275 优先证据、#307 正式记忆权限联合：Windows 17/17（63.019s），WSL 17/17（4.643s）；未改变原本地语义、普通私密/撤回和模型预算。文档检查最近 751 份、66 决策、链接与 JSON 正常。所触原模块均为未跟踪候选源码，未提交/推送。
- 非真实 Qwen/Gemma 测速、ECS 负载或公网/手机/QQ 使用验收。实际 PC 假模型返回合成向量，谨慎判断真实中文/日文语义质量应沿用已批准模型联合验收。实际网络/电脑负载仍需在单独签权及安装后核对；短时不同步仅词法不阻塞等候模型，严格双端一致性可能使频繁写入时词法回退变多。3s challenge / 10s confirm socket 读超时；实际同步观察与远端刚发生撤回之间仍遵循用户已接受双域异步限制。

## 断点与下一步

- 源码及专项稳定，交主控 #312 统一 allowlist/冻结和实际双端安装规划；后续不自行改代码。本轮无遗留进程或网络操作。
- 进入实际部署前需要独立机主签权、#307 成功的真实 PC 语义配置、两端真实普通 native 状态和已有私有 PC 方向 TLS 通道，按 #305 规划审核/安装。未经用户另行许可，不实际提交当前查询、打开真实端口、读取生产原文、调用 PC 模型或 QQ/付费服务。