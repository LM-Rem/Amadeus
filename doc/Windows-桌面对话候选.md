# Windows 桌面对话候选 .100

这是给现有 Windows 电脑的独立、未签名私用候选。它包含新的桌面对话界面：本机文字回复生成时可「打断并发送」或 Ctrl+Enter；主窗提供中文、日语、双语和隐藏四种实时字幕。默认仍是中文字幕、日语 F1；切换字幕不改归档原文。它不含模型、角色、语音、私有资料、Android 或云组件。

## 一键确认新功能装得上

把外层 `Amadeus-Windows-Local-0.1.0-preview.100.zip` **解压到新目录**，不要只在压缩文件预览里双击。电脑需要已有的带 Tk 的 Windows Python（本轮使用 Python 3.13）。双击其中的 `Amadeus-Check-Conversation.cmd`。

检查先核对内包和管理器，再由实际管理器把它们装进一次性临时目录。两个独立 Python 进程只加载**刚装的**代码，用隐藏的真实窗口和合成问答检查「打断并发送」、字幕切换和私密清除。通常约半分钟，等它显示「通过」。完成后临时安装与合成记录随即清理，不激活你的日常版本。未接声卡、不开麦、不请求 Ollama、不联网；成功并不代表真实推理延迟或 Live2D 听感达标。摘要用于核对这次私用工件，不能代替发布者签名。

## 手动保留一个独立安装

要保留候选供自己试用，在刚解包的目录打开 PowerShell，逐条执行。任何一步失败就停下，不要覆盖或重建旧目录来消除报错。

```powershell
$m = '.\Amadeus-Manager-0.1.0-preview.100.pyz'
$b = '.\Amadeus-0.1.0-preview.100.zip'
$r = Join-Path $PWD 'installed-local-preview'
python -I -B $m --root $r verify $b
python -I -B $m --root $r install $b
python -I -B $m --root $r activate 0.1.0-preview.100
python -I -B $m --root $r launch mock
```

`mock` 是独立模拟聊天，不是角色/语音体验，不会打开新的本机文字插话流程。要真正对话，已配置好的用户继续双击原项目的 `Amadeus-Live2D.cmd` 即可。若要在**候选安装**用自己现有的、匹配的 Live2D 与 F1 素材，应使用装了对应依赖的 Python 运行同一管理器的 `launch live2d --material-root <已核对的本机素材根>`，并另备本机 Gemma/Ollama；不会自动下载。这个素材预览使用一次性会话，不是日常永久档案。此包的无声自检不执行这项操作。

## 回退与边界

先关预览窗。若独立根里已装过 .99，可用同一管理器 `--root $r activate 0.1.0-preview.99` 切回；否则关闭 .100，回到原有入口即可。不同版本的资料目录分开，不合并、不迁移。不要把 `--root` 设成日常档案。此包不包含 .99，不会更新手机端或开放服务。
