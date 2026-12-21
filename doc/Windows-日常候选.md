# Windows .107 日常候选

本版在 .106 基础上改进具名日程的中日文日期比较与同日、缺项回答；普通写作、翻译等文本任务不应误触日程查询。历史版本已整合日程同名歧义处理、长回复第九块起的跟声字幕和关窗后未读文本清理。安装管理器对暂存目录改名时的短暂拒绝最多重试四次，累计等待 750 毫秒。续读和重试会随输出块恢复主窗字幕，关闭字幕后不回填隐藏期间内容。可用中文或日文同时核对最早日期和当前安排。手动续读或重试后，最后一块确认排空才显示「本轮朗读已完成」。

这是供个人首验的独立预览，不是正式版，也不自动替换现用 Amadeus。保留 .102 的角色和朗读原位重试、字幕与按住插话。独立角色窗口增加「适应素材／半身／近景」：默认适应素材，窗口缩放保留选择，重新打开回到默认。包中只含程序，不含模型、角色资产、依赖或个人数据。

## 解包自检与独立安装

完整解压 `Amadeus-Windows-Local-0.1.0-preview.107.zip` 到一个新目录。使用已装带 Tk 的本机 Windows Python 3.13+，双击 `Amadeus-Check-Conversation.cmd`。这会在临时安装中跑五项合成窗口检查，随后清理；**不会启动真实模型、收音播放、角色浏览器或联网**。缺件或混入其他版本时不要绕过检查，重新解压可信本地副本。

要保留一份独立安装，在解包目录使用 PowerShell：

```powershell
$m = '.\Amadeus-Manager-0.1.0-preview.107.pyz'
$b = '.\Amadeus-0.1.0-preview.107.zip'
$r = Join-Path $PWD 'installed-daily-preview'
python -I -B $m --root $r verify $b
python -I -B $m --root $r install $b
python -I -B $m --root $r activate 0.1.0-preview.107
python -I -B $m --root $r launch mock
```

`mock` 不开模型或音频。本人要体验实际角色时，在已准备且核验本机素材/依赖的独立安装中才运行 `python -I -B $m --root $r launch live2d --material-root '<可信本机素材根>'`。如同一独立根已装 .102，关闭预览窗口后，运行 `python -I -B $m --root $r activate 0.1.0-preview.102` 回退，两个版本的档案各自保留。不要使用日常数据目录作为安装根。

## 构建、首验与集成边界

在仓库根使用同一套 Windows Python。生成器复用原版本语法、成员白名单、管理器、五项自检与固定摘要，不加入新依赖。重复运行时仅复用逐字节相同的输出；已有任何同名不同内容都拒绝，不提供覆盖选项。

```powershell
python -B -X utf8 -m tools.build_windows_daily_candidate
python -B -X utf8 -m tools.verify_windows_daily_candidate
```

此为实验候选，.106 现场默认保持不变。冻结 .107 已通过[本机普通与冲突双回放](First-story-local-gate.md#日常版复验)，不等于真机验收或生产发布。首验取以下同一组文件：

- 标准 ZIP：`build/windows-preview/Amadeus-0.1.0-preview.107.zip`，SHA-256 `a49c21c2728daf729580fec155d7ae4ed6ccb2124475299868a780a519cd7681`。
- 管理器：`build/windows-preview/Amadeus-Manager-0.1.0-preview.107.pyz`，SHA-256 `4fe63d47f8fa7fe200370a6224a1617fbab50eb9315ec1f477e6b47190ef8079`。
- 可解包外包：`build/windows-local-candidate/Amadeus-Windows-Local-0.1.0-preview.107.zip`。

专项验证要求另有原 .102 标准 ZIP；从最终 .107 外包的带空格副本运行批处理，验证错包和缺件被拒，再用真实管理器在仓库内临时根做 `.102 → .107 → .102` 和合成档案恢复。新包绑定三档角色界面的 HTML/CSS/JS 原始字节；该项不代替实际 WebGL 或主观画面评测，更不代替首验的 Windows + Android 故事、麦克风和听感。

**主控整合后重建：** 冻结的首验快照不代表并行分支全部纳入。若当前白名单源码已变化，先用 `python -B -X utf8 -m tools.build_windows_daily_candidate --inspect` 只生成临时快照摘要，审阅纳入的实际文件与改动，核准摘要后在新目录重建。不要仅凭新摘要自称通过验收。

```powershell
$reviewed = '<人工核准的完整小写 SHA-256>'
python -B -X utf8 -m tools.build_windows_daily_candidate --integration daily-integration-r1 --preview-sha256 $reviewed
python -B -X utf8 -m tools.verify_windows_daily_candidate --integration daily-integration-r1 --preview-sha256 $reviewed
```

结果在 `build/daily-integration-r1/windows-preview/` 和 `build/daily-integration-r1/windows-local-candidate/`，自检只认该组新摘要。同版本号的独立集成快照必须用**另一个空安装根**，不得与冻结首验包互换或覆盖；持久发布需新版本号。原 .102、普通入口及用户资料不动。
