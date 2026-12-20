# Windows .102 对话恢复候选

这是一份个人本机试用包，包含 .101 的文字、字幕及按住插话，再加上两项恢复：
- **重试角色。** 若素材、本机浏览器暂缺或角色窗口启动失败，补齐后可在聊天顶栏重试，不必关掉会话，不丢未发草稿。表现控制器缺失仍要补齐后重开。
- **重试朗读。** 普通本机的固定声或输出失败时，当前完整回复仍可从没有完整排空回执的日语块重试。不重播已确认的语句块，也不重新问模型；没完整播完的半块可能从头。切到私密、静音或下一轮后不继承重试。

## 解包后先双击自检

把 `Amadeus-Windows-Local-0.1.0-preview.102.zip` 完整解压到新目录。使用已装带 Tk 的 Windows Python 3.13+，双击 `Amadeus-Check-Conversation.cmd`。这会从临时安装打开隐藏测试窗口，检查好后清理。实际回退或安装持久版本请用包内管理器，不要把内包手工解进原项目。

自检用合成角色/浏览器与音频替身，**不开真实浏览器、麦克风、声卡、模型或网络**，不碰日常档案。会验证缺素材后的原位恢复、故障后只重试未排空块、取消和切私密后迟到的结果不会接上。缺内包或混入旧版时直接拒绝；请完整重新解压本地可信副本。它不证明真机音色、听感、首音或角色画面已验收。本包未签名，不带模型、资产、真实资料或 Android。

## 可选：保留独立安装

在解包目录打开 PowerShell。使用本机可信 Python，不要把 `--root` 指向日常档案。

```powershell
$m = '.\Amadeus-Manager-0.1.0-preview.102.pyz'
$b = '.\Amadeus-0.1.0-preview.102.zip'
$r = Join-Path $PWD 'installed-local-preview'
python -I -B $m --root $r verify $b
python -I -B $m --root $r install $b
python -I -B $m --root $r activate 0.1.0-preview.102
python -I -B $m --root $r launch mock
```

`mock` 是模拟对话，不启动角色、真实语音或 Gemma。若要在这个安装中运行角色，使用装好对应依赖的 Python、已配置的本机 Gemma/Ollama，以及明确核验的本机素材根：

```powershell
python -I -B $m --root $r launch live2d --material-root '<可信本机素材根>'
```

角色素材预览使用一次性会话。日常使用仍可双击已配置过的原项目 `Amadeus-Live2D.cmd`。等待做物理键盘、麦克风、出声和真实角色画面验收时，参阅原项目的 `doc/Windows-本机验收清单.md`；不需要为了验收先移走文件或破坏配置。

如果同一个独立安装根已经装过 .101，先关预览窗，再运行 `python -I -B $m --root $r activate 0.1.0-preview.101` 回退。此包不含 .101；候选档案不会搬移、合并或替换日常档案。
