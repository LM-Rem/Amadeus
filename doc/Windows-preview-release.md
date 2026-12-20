# Windows 离线预览发行

这是 Q60、Q61、Q65 的**源码预览发行**，不是 1.0、签名安装服务或模型安装。现用 Amadeus 入口、全局用户库和手机/USB 不变。管理器只处理显式指定的本机构建预览包，在独立目录并行保留版本。

## 本机生成与受信拷贝

在项目根运行 python tools/build_windows_preview.py --version 0.1.0-preview.4，可在忽略目录 build/windows-preview 生成新文件。运行同一命令加 --manager，另生成 Amadeus-Manager-0.1.0-preview.4.pyz；一同手工拷到自己信任的机器。版本号不能覆盖。预览 ZIP 仅含白名单源码、文档及启动材料；不含模型、第三方角色／声音资产、数据、.venv、工具链、密钥、签名或运行日志。管理器与 ZIP 都是本机构建、未签名的文件；SHA-256 验证传输与内容对应，不证明第三方身份。请只运行来源可信的这套文件。

## 使用

以下命令以 0.1.0-preview.4 为例。在拷贝的目录使用带 Tk 的 Python 3.13。如在原仓库，也可用 Amadeus-Windows-Preview.cmd 代替每行前两个词；其默认安装根为项目下 build/windows-preview/installed。便携管理器默认安装根在 PYZ 同目录的 installed-preview，可用 --root 指向另一个独立空目录。不要指向现有用户库或非空目录，也不要直接运行 ZIP 内的原入口做升级。

    python Amadeus-Manager-0.1.0-preview.4.pyz verify Amadeus-0.1.0-preview.4.zip
    python Amadeus-Manager-0.1.0-preview.4.pyz install Amadeus-0.1.0-preview.4.zip
    python Amadeus-Manager-0.1.0-preview.4.pyz activate 0.1.0-preview.4
    python Amadeus-Manager-0.1.0-preview.4.pyz launch smoke
    python Amadeus-Manager-0.1.0-preview.4.pyz status

- verify 校验白名单、路径、成员、体积和每文件摘要，不运行解包代码。install 只写新版本，不自动激活、下载或安装依赖。activate 验证已安装文件，原子切换活动版本，不改聊天数据，也不启动应用。
- launch smoke 从**已安装版本**启动真实但隐藏的 Tk、SQLite 和 Mock，使用临时合成会话，无声、不联网。launch mock 打开可见离线聊天，launch gemma 显式使用已有本机 Ollama；不会自动装模型。launch check 给出实际机器材料缺项；因为不捆绑第三方模型、Live2D 与 TTS 文件，缺这些可选材料属于预期。
- 每个安装版本有独立预览档案。切换回旧版的方法是关闭在用窗口后 activate 已验证旧版本；不搬记录、不强降原 DB 版本、不操作日常程序。跨版本共享和真实资料迁移不是本版能力。

## 验收界线

已核验 Windows 真实启动器和同机便携管理器、两个独立版本安装/激活/回退、各自真实 Tk 与本机合成会话、错误 ZIP 与已安装内容变化拒绝、离线文件边界。未在另一台机器安装、未提交或公开发布文件；实际 Live2D、Gemma、F1 和手机素材依赖仍单独验收。

## 已安装的本机素材预览

另行准备一个本机固定磁盘素材根：按既有 Live2D 文档提供 assets/live2d/runtime 与 assets/live2d/kurisu，按语音依赖文档提供 models/supertonic-3。可用已有项目素材目录，不要指向安装目录或普通 Windows 应用数据目录。只接受预览内固定摘要的已知文件；不扫描素材目录，也不启动其中的程序、DLL 或脚本。已随应用安装的 viewer 渲染核验后的 Live2D 资源，独立预览使用包内轻量口型控制器。固定 F1 仅从校验后的临时资料读取；退出时清理，素材目录和已安装版本不变。

    python Amadeus-Manager-0.1.0-preview.90.pyz launch check --material-root D:\LocalMaterials
    python Amadeus-Manager-0.1.0-preview.90.pyz launch live2d --material-root D:\LocalMaterials
    python Amadeus-Manager-0.1.0-preview.90.pyz launch live2d-smoke --material-root D:\LocalMaterials

示例版本须同时使用同版本新构建的 ZIP 和管理器。check 只校验素材、浏览器及必要 Python 模块的存在，不连接 Ollama、打开音频设备或写预览库。live2d 用现有本机 Gemma 4 12B、V3、F1，须已有 Ollama 运行和对应模型，不启动服务、下载模型或切换云端。对话临时保留，关窗清理，不使用普通 APPDATA 会话，也不保留预览对话，不是迁移。此入口不接入独立 ASR 素材。live2d-smoke 以隐藏 Tk、独立 Edge 与离线 F1 合成验证，不播放、不启用麦克风、不请求 Gemma；口型控制用于试用，不等同真实声卡或更完整表现验收。


## 实装静音链路验收

从支持该模式的新便携管理器启动：

    python Amadeus-Manager-0.1.0-preview.93.pyz launch live2d-verify --material-root D:\LocalMaterials

这一显式命令只检查既有回环 Ollama 的目标 Gemma。无服务、未安装、状态未知、已有其它模型加载或已加载目标的上下文不匹配时不发送提示，退出码 3；待已有 Ollama 和准确模型可用后重试。若只有已安装目标且没有别的模型正在驻留，一次合成问答可使它自然首次加载；不启动或停止服务、不下载、不切换或卸载模型。不用于正在使用电脑模型的时段。

验证程序在隔离的临时安装预览会话中，经实际 Windows Tk 提交固定合成问题，核对 Gemma/V3 完成记录与双语字幕，F1 通过真正的播放器链路，用模拟输出设备统计非静音 PCM，并观察 PCM 口型数据发布到角色本机通道。角色另做真实 Edge 就绪检查；有口型发布不等于录屏观测到每一帧。没有输出声音、没有麦克风/系统音频采集，也不修改音量。若超时或任何验证未过，报告该阶段和退出码 2；不把 Mock、单独合成或模型登记当作通过。

实装记录：0.1.0-preview.93 在本机由同版本便携管理器独立安装并激活，隐藏 Tk、目标 Gemma/V3 一轮、中文 Tk 字幕、F1 的静音终端 PCM、真实 Edge 角色就绪和同一 PCM 对应口型发布均通过，退出码 0；未新增安装资料目录或验收临时残留，随后重新激活复核完整性。暖态整条命令约 15.73 秒，包含本地摘要、资料暂存、浏览器、问答和清理，不表示首次出声。没有逐帧观察浏览器口型或验证真实音频设备及听感；在没有可用本机 Gemma 的环境，仍可先用明确标记 Mock 的 live2d-smoke 校验静音与渲染路径。

## 日期与改期原因预览

0.1.0-preview.96 包含工作侧栏日期核对、日常多次改期问答和窗口布局恢复。沿用上面的安装方式，将管理器、安装包和激活版本一并替换为 0.1.0-preview.96。启动 launch mock 后，可按[手册](P1使用手册.md)核对日期。没有打入合成 TLS 服务、测试证书或手机 APK。

仓库根下可在 windows_preview_roundtrip 命令追加 --dates。新版本安装完毕后，夹具从已安装目录使用独立临时库和 Mock 核对日期、原因、真实 Tk 工作侧栏及私密关窗，然后继续验证两套档案和回退。

## 连接版日程核对

0.1.0-preview.97 与新版 Pocket 连接版配合，联机同步排除已暂停主题的关联对话，并清除对应朗读。手机选择问题后仍需明确发送。原有电脑档案与独立预览档案保持隔离。

0.1.0-preview.98 接受 Pocket 连接版明确确认的可选改期原因，沿用普通对话和原修订关联。无原因的老草稿仍可提交。

0.1.0-preview.99 可核对 Pocket 草稿原修订与电脑最新修订是否属于同一段安排。手机需另行确认重新起草及提交。
