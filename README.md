# Amadeus

> **目标架构**　[开发路线](doc/项目开发路线图.md)已改为浏览器统一登录、云端流式语音和电脑独立服务，云与电脑双向同步。下方的浏览器入口是本机文字预览，不是生产云服务。

Amadeus 是一个面向 Windows 和 Android 的个人数字陪伴与研究助手，优先在设备本地运行。它能和你聊天、帮你回顾经历和日程，并让你核对它记住了什么、依据哪条原文。

**新会话先看[项目速览与进度](doc/项目开发路线图.md)**，接手改动再查[当前交接](doc/handoff/README.md)。[历史归档](doc/archive/README.md)按需检索。

## 现在可以做什么

- **在 Windows 聊天。** 用本机 Gemma 对话，Live2D 角色随语音动作，默认日语朗读、中文字幕。可以按住说话、检查转写再发送，或按 Esc 打断。
- **回顾和管理记忆。** 查原文、改期原因和后来更正的内容；也可主动选取文件提问。普通模式的对话默认保存在本机，私密模式不保留聊天记录。
- **在 Android 上离线聊，或连接电脑。** Pocket 可独立进行文字对话。连接版可通过可信 USB 配对、查看电脑日程、核对并提交带可选原因的离线改期草稿。若电脑也改了期，可[核对日期差异](doc/Android客户端设计.md)后重新起草。独立试点已在实体手机同一 Wi-Fi 下验证合成日程改期与撤回，电脑关机后的移动网接管仍待验收。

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

## 从 Windows 开始

1. 新工作区先按[桌面配置指南](doc/Live2D表现系统设计.md#windows-一键体验)准备本机模型、语音和角色资源。这些不随仓库分发。
2. 关闭已打开的 Amadeus 客户端，双击 [Amadeus-Live2D.cmd](Amadeus-Live2D.cmd)。出现聊天窗口后，输入「你好」即可开始。

打不开时，先运行 [Amadeus-Check.cmd](Amadeus-Check.cmd) 检查本机依赖。

## 文档

[使用手册](doc/P1使用手册.md) · [Android 使用与连接](doc/Android客户端设计.md) · [项目方案](doc/项目方案.md) · [开发与验收](doc/测试与验收标准.md)
