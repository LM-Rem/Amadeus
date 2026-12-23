# Amadeus

> **目标架构**　[开发路线](doc/项目开发路线图.md)已改为浏览器统一登录、云端流式语音和电脑独立服务，云与电脑双向同步。下方的浏览器入口是本机文字与语音预览，不是生产云服务。

Amadeus 是一个面向 Windows 和 Android 的个人数字陪伴与研究助手，优先在设备本地运行。它能和你聊天、帮你回顾经历和日程，并让你核对它记住了什么、依据哪条原文。

**新会话先看[项目速览与进度](doc/项目开发路线图.md)**，接手改动再查[当前交接](doc/handoff/README.md)。[历史归档](doc/archive/README.md)按需检索。

## 现在可以做什么

- **在 Windows 聊天。** 用本机 Gemma 对话，Live2D 角色随语音动作，默认日语朗读、中文字幕。可以按住说话、检查转写再发送，或按 Esc 打断。
- **回顾和管理记忆。** 查原文、改期原因和后来更正的内容；也可主动选取文件提问。普通模式的对话默认保存在本机，私密模式不保留聊天记录。
- **在 Android 上离线聊，或连接电脑。** Pocket 可独立进行文字对话。连接版可通过可信 USB 配对、查看电脑日程、核对并提交带可选原因的离线改期草稿。若电脑也改了期，可[核对日期差异](doc/Android客户端设计.md)后重新起草。独立试点已在实体手机同一 Wi-Fi 下验证合成日程改期与撤回，电脑关机后的移动网接管仍待验收。
- **在浏览器访问私用 ECS 云端全屏版（备案前 IP 过渡入口）。** 通过公网 IP 高位端口 HTTPS（独立 Nginx 反代 → 仅回环后端）打开全新全屏 Live2D 前端，登录后自动加载私用角色包，支持实时北京百炼文字对话、整轮连贯日语朗读与口型联动、日程簿、对话记录及设备管理。决策与部署见 [ADR 0026](doc/adr/0026-备案前公网IP高位端口HTTPS接入.md) 与 [ECS-IP 部署手册](deploy/https-edge/ECS-IP-DEPLOY.md)。

- **正式配对的独立电脑 Web。** 运行 [Amadeus-PC-Synced.cmd](Amadeus-PC-Synced.cmd)，可离线使用本地模型及独立库，恢复连线后与云端同步普通记忆和日程。当前 #149 正式配对已实测，详见[日用入口](doc/正式电脑配对日用.md)。

## 浏览器文字预览（W1，本机）

W1 不用安装客户端或模型：可登录、文字聊天、管理日程和撤销其他登录。回复标有「离线模拟」；数据库与日常版隔离，不迁移旧记忆，也没有 TTS。只用合成资料试用。

在项目根目录打开新的 PowerShell，输入本轮口令：

```powershell
$dir = Join-Path $env:LOCALAPPDATA 'Amadeus-W1-Demo'
New-Item -ItemType Directory -Force -Path $dir | Out-Null
$env:AMADEUS_WEB_PASSWORD = [System.Net.NetworkCredential]::new('', (Read-Host 'W1 登录口令' -AsSecureString)).Password
try {
    python -m amadeus.web --db (Join-Path $dir 'demo.sqlite3') --port 8765
} finally {
    Remove-Item Env:AMADEUS_WEB_PASSWORD -ErrorAction SilentlyContinue
}
```

打开终端显示的 `http://127.0.0.1:8765/`，用刚才的口令和自选的设备名称登录。要试两个会话，使用普通窗口和隐私窗口登录同一地址（同一配置的两个标签页通常共享登录）。在一边添加「纸桥实验」，在另一边改期，再问「我的日程有哪些？」。按 Ctrl+C 结束服务；重启后重新登录，继续读取同一个 W1 库。此地址只供当前电脑，不是给手机或局域网使用的地址。

## 双节点文字预览（W5–W6，本机）

可以在同一台电脑运行模拟云和电脑两个节点，用两个独立数据库演练断线保存、改期冲突和同步。两端都只允许本机访问；没有真正的云服务、模型、语音或现有资料导入。

在项目根目录开两个 PowerShell。每个窗口先执行下面的准备命令；为浏览器分别选不同的试用口令，为两个节点输入同一个临时随机同步令牌（32–256 个可见 ASCII 字符，不含空格，不与浏览器口令共用）。

```powershell
$dir = Join-Path $env:LOCALAPPDATA 'Amadeus-W5W6-Demo'
New-Item -ItemType Directory -Force -Path $dir | Out-Null
$env:AMADEUS_WEB_PASSWORD = [System.Net.NetworkCredential]::new('', (Read-Host '此节点的浏览器登录口令' -AsSecureString)).Password
$env:AMADEUS_SYNC_TOKEN = [System.Net.NetworkCredential]::new('', (Read-Host '两节点共用的临时同步令牌' -AsSecureString)).Password
```

模拟云窗口：

```powershell
try {
    python -m amadeus.web --node cloud --db (Join-Path $dir 'cloud.sqlite3') --port 8766
} finally {
    Remove-Item Env:AMADEUS_WEB_PASSWORD, Env:AMADEUS_SYNC_TOKEN -ErrorAction SilentlyContinue
}
```

电脑窗口（可以先于模拟云启动）：

```powershell
try {
    python -m amadeus.web --node pc --peer http://127.0.0.1:8766 --db (Join-Path $dir 'pc.sqlite3') --port 8767
} finally {
    Remove-Item Env:AMADEUS_WEB_PASSWORD, Env:AMADEUS_SYNC_TOKEN -ErrorAction SilentlyContinue
}
```

分别打开终端显示的两个地址，各用自己的浏览器口令。先同步一条合成日程，再在电脑页面暂停同步，在两边把同一条日程改为不同日期。恢复同步后核对胜出的日期与历史；也可以先停模拟云，在电脑保存，等重开模拟云后查看待同步数归零。可以按 Ctrl+C 停止任一节点。重开后重新登录，并继续用原数据库与配套同步状态文件；不要混用 W1 或日常库。[恢复注意事项](doc/P9云端同步服务设计.md#本机双节点的恢复与边界)。

## 让电脑为浏览器生成文字（W2 / W4）

在上面的双节点命令里，给**两个进程**都加上 `--compute mock`，建议另选一个全新的试用目录。打开模拟云页面，登录，在对话框上方的「文字回复方式」选 `fixture-b` 后发送：回复会标出这个模型，**推理在电脑，记录先保存在当前登录的云节点**。选「当前节点 · 离线模拟」则不调用电脑模型。两种选择均无语音。只用合成资料，模型目录、浏览器口令和节点令牌不是同一回事。

- 在「取消生成」可用时点击，服务确认后不写入本次问答，保留输入；若已先保存，会显示已保存。电脑掉线后，所选模型显示不可用，不会自动改用模拟或其他模型。回执丢失时先点「核对原请求」，别重新输入一遍。
- **不接模拟云也能用**：在上文已设置浏览器口令的 PowerShell 中运行 `python -m amadeus.web --node pc --compute mock --db (Join-Path $dir 'standalone.sqlite3') --port 8768`。不传 `--peer`，无需同步令牌。登录终端打印的回环地址，选模型或编辑日程，保存于独立电脑库，不同步。结束后清除该窗口内的试用口令。该 HTTP 地址不能给手机访问。
- **已有本地 Ollama 的可选模式**：两端使用 `--compute ollama --compute-model gemma4:12b-it-q4_K_M` 代替 mock（独立电脑只改本机）。仅列出已安装且正驻留、本机允许的确切模型。不会替你启动服务、加载模型、重新下载或调用云 API；本轮浏览器联测用的是 mock，不代表真实 Gemma 速度或效果。
- **[HTTPS 独立电脑入口与证书准备](doc/第三阶段电脑独立服务.md)**：`python -m amadeus.web_lan --help`。默认仅监听 HTTPS 回环，需单独设置进程环境变量 `AMADEUS_PC_PASSWORD` 和提供受浏览器信任、匹配该 IP 的证书及私钥。只有确实要让家庭设备访问时才显式指定 `--allow-lan --bind <电脑私网IPv4>`；不要开放公网端口或绕过证书警告。真实同网手机验收另做，电脑关机不能提供此服务。

开发复验：`node clients/web/verify-ui.mjs --compute`（Windows、Edge、临时空库和合成文字）。[验收范围](doc/测试与验收标准.md#第三阶段文字预览w2w4) · [协议](doc/API与通信协议.md#第三阶段浏览器算力接口)。

## 浏览器语音预览（第四阶段，本机）

模拟云页面可以让电脑生成文字，再由页面所在节点分段合成、播放，并显示同一段的日语与中文字幕。此处用可识别的**演示音**验证时序，不代表角色声音。待机、收到文字或切换页面都不自动播放；点击已保存回复旁的朗读按钮，按 Esc 或「停止」打断。

只试本机语音时，沿用[双节点准备命令](#双节点文字预览w5w6本机)的两套口令、同步令牌和临时目录，改用以下两条启动命令；如果 8766/8767 已被占用，请先停止此前自己的演练进程，或两边一起改用新端口。

```powershell
# 模拟云窗口
python -m amadeus.web --node cloud --db (Join-Path $dir 'voice-cloud.sqlite3') --port 8766 --compute mock --voice mock
# 电脑窗口；这里只启用双语文字，不启用 TTS
python -m amadeus.web --node pc --peer http://127.0.0.1:8766 --db (Join-Path $dir 'voice-pc.sqlite3') --port 8767 --compute mock --compute-bilingual
```

打开模拟云页面，从模型列表选「电脑 · fixture-b（模拟模型）」，发送一条合成消息。回复保存在云页面所在节点并进入通常的副本同步，音频不入库、不随消息同步。旧规则纯文本仍可读，但不是可朗读的双语句组。电脑独立回环 HTTPS 的证书和登录方式见[电脑独立服务](doc/第三阶段电脑独立服务.md)；在该启动命令追加 `--voice mock` 可在不启云进程时同样合成，保留默认回环绑定，不允许家庭网启用本预览语音。本机角色页是可选的私用预览，不需要角色资源也能测试文字和演示音。

同一回环节点上，可在两个**独立**浏览器会话登录：第一边点击「朗读」，另一边对**同一条**回复点击「接续朗读」。原窗口先停播，再由新窗口从第一个没有完整播完的段落开始；已播完的段落不重读。普通 Esc 停止不会把播放权自动交给另一端。此功能不是跨节点接续，也未在独立电脑 HTTPS 或手机移动网启用。

[协议](doc/API与通信协议.md#第四阶段浏览器语音接口) · [验收边界](doc/测试与验收标准.md#第四阶段浏览器语音预览)。这不是独立云服务器部署，也没有开通付费服务、手机移动网、电脑关机后的云服务或正式跨设备接管。 [第五阶段的实机步骤与授权清单](doc/第五阶段实机验收指南.md)。

## 独立主机候选（第五阶段，仅回环）

可把同一份 ZIP 放到另一台主机，从空目录启动独立的 HTTPS 合成候选，不依赖桌面 Amadeus 或 Ollama。可登录、管理日程、用固定模拟模型聊天和播放演示音。此候选只监听 `127.0.0.1`，**不是生产云端，也不能让手机直接访问**。[构建、验包与操作](doc/第五阶段实机验收指南.md#先验独立主机合成候选仅回环)。

## 从 Windows 开始

1. 新工作区先按[桌面配置指南](doc/Live2D表现系统设计.md#windows-一键体验)准备本机模型、语音和角色资源。这些不随仓库分发。
2. 关闭已打开的 Amadeus 客户端，双击 [Amadeus-Live2D.cmd](Amadeus-Live2D.cmd)。出现聊天窗口后，输入「你好」即可开始。

打不开时，先运行 [Amadeus-Check.cmd](Amadeus-Check.cmd) 检查本机依赖。

## 文档

[使用手册](doc/P1使用手册.md) · [Android 使用与连接](doc/Android客户端设计.md) · [项目方案](doc/项目方案.md) · [开发与验收](doc/测试与验收标准.md)
