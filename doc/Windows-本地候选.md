# Amadeus Windows 本地候选 .99

这是一套**只供本机试用**的便携预览，不是公开发行或正式安装器。它把已单独校对的 .99 Windows 预览 ZIP、同版管理器和摘要放在一起。不包含模型、角色/语音素材、APK、云服务、真实聊天档案或密钥。原有 `Amadeus-Live2D.cmd`、日常档案和手机/USB 不变。

## 从空目录试用

1. 把外层本地候选 ZIP 解到自己信任的**新目录**。不要把内层 ZIP 手工解进当前 Amadeus 或 APPDATA。
2. 在解包目录打开 PowerShell。使用已有带 Tk 的 Python（已验证 Python 3.13）；`python` 不在 PATH 时，用本机可信的 Python 完整路径替换。文件的 SHA-256 可对照同包的 `SHA256SUMS`，摘要用于检查内容，不是发布者签名。

```powershell
$manager = '.\Amadeus-Manager-0.1.0-preview.99.pyz'
$bundle = '.\Amadeus-0.1.0-preview.99.zip'
$root = Join-Path $PWD 'installed-local-preview'
python -I -B $manager --root $root verify $bundle
python -I -B $manager --root $root install $bundle
python -I -B $manager --root $root activate 0.1.0-preview.99
python -I -B $manager --root $root launch smoke
```

`launch smoke` 用真实但隐藏的 Tk 窗口和临时合成问答检验本机安装，无声、不联网。任一步报错就停止，不要覆盖原文件。通过后可以打开一个可见的离线模拟对话窗口：

```powershell
python -I -B $manager --root $root launch mock
```

这是 Mock 窗口，不等同于已运行 Gemma、F1 或 Live2D；本轮不会替你装模型、读取角色素材或打开麦克风。要体验原来的真实模型，继续使用已配置的原 Windows 入口；本地候选尝试失败也不会影响它。

## 档案与回退

本地预览资料只在上面明确指定的独立根目录内。不要把根目录指向现有日常档案。没有迁移你的私人资料，也没有自动从其他版本读记录。如果同一个独立根内另有已验证的 .98，先关窗，再由管理器 `activate 0.1.0-preview.98`；否则直接关闭候选、回到日常入口。本交付包不包含 .98 安装包。

## 与手机和云分开

这份候选只验证 Windows。一并试验 Pocket 或未来手机移动网时，另走项目的 `Amadeus-Field-Check.cmd status`。目前同名 Pocket APK 不匹配原验收绑定，不能拿这个组合充当跨端候选。即使本机回环试点曾通过，「电脑真实关机、手机用移动网改期，随后核对撤回和恢复」仍需要独立于电脑的授权私域试点、支持该已验证端点的候选手机客户端，以及真实设备上的定向验收。本轮不部署、不买服务器，也不要求提前操作手机。
