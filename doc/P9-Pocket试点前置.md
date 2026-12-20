# Pocket 私域试点前置候选

这是与日常 Pocket 可并装的独立候选。它保留手机本地聊天和可信 USB 入口，在普通模式新增「私域试点（仅合成）」。只用于检查从 Pocket 进入受限试点的流程，不是生产云、普通记忆云同步或端侧身份迁移。

## 单回包试点候选（优先）

- ARM64 用 `build/Amadeus-Pocket-P9-Single.apk`，x86_64 模拟器用 `build/Amadeus-Pocket-P9-Single-x86_64.apk`。是原独立试点候选的同签名 versionCode 2，可正常覆盖**旧试点候选**；不覆盖或迁移日常 Pocket。Pocket 自身仍需 Android 11 或更高，无 Android 10 降级；旧设备可直接打开它支持的独立试点。
- 在候选普通模式点「私域试点（仅合成）」→明确选择下列一项→核对再点「打开所选应用」。缺失、身份或版本不符都留在 Pocket，不自动安装、发现、切换或连接。
  - 「单回包 · 私域 v5（推荐）」打开已验 `Amadeus-P9-Private-Device.apk` 的明确入口。
  - 「单回包 · Android 10 r2」打开独立的 `Amadeus-P9-Private-Device-Android10-r2.apk`，首次仍按这份独立设备身份审批。
  - 「旧版兼容 · v2（三文件）」只打开原单独安装的私域 v2；保留旧资料和独立选择，不在两个方案间迁移，亦不作为失败后的自动回退。
- 两个单回包选项进入各自的「生成设备申请」「选择批准回包」页面。用 [Windows 离线设备管理](P9-Windows离线设备管理.md) 逐项人工核对，试点内仍要手动连接；Pocket 不传草稿、聊天、URI、口令、证书、回包或网络配置。私密模式无入口。
- 构建与验包用下面同样参数，把 `--pocket-p9-candidate` 换成 `--pocket-p9-single`，目标文件用相应 Single APK。只编译独立候选，不给普通 Pocket 增加试点可见声明。

## 使用（旧候选 v1）

1. 本机使用与设备 ABI 对应的候选：ARM64 `build/Amadeus-Pocket-P9-Candidate.apk`；x86_64 模拟器 `build/Amadeus-Pocket-P9-Candidate-x86_64.apk`。候选为新的 `org.amadeus.pocket.p9candidate`，不会覆盖日常 Pocket，也不会读取或迁移日常应用沙箱。已安装日常 Pocket 可以保留。
2. 在候选普通模式点「私域试点（仅合成）」→「打开独立试点」。缺少原签名的 [独立私域试点 v2](P9-私域合成试点.md#android-v2-同签名更新)、版本不符或 Android 不允许启动，均留在 Pocket；不会下载、安装或联网。
3. 进入试点仍默认未连接，配置、CA、手机身份只能在试点自己的文件选择器中选，手动点击连接后才会拨号。没有合成服务也可验收进入；不要将普通记录、实体资料或账号凭据放入此路径。按系统返回键回到 Pocket；USB 记忆连接需按既有流程重新开启。
4. 私密模式不显示入口。若正在回复或导出，须先完成再打开。去留不改变默认模式，也不传普通对话、改期草稿、URI、口令、回执或网络配置；被核验的独立应用按 Android UID 分开，试点原安全边界维持不变。

## 离线构建与验收

使用项目既有 Android SDK、Studio JBR、NDK 和本机已核对的模型：

```powershell
python tools/build_android_preview.py --pocket-p9-candidate --abi arm64-v8a --sdk D:\Code\AndroidSDK --studio 'D:\Code\Android Studio'
python tools/check_android.py --pocket-p9-candidate --abi arm64-v8a --sdk D:\Code\AndroidSDK --java 'D:\Code\Android Studio\jbr\bin\java.exe' --apk build\Amadeus-Pocket-P9-Candidate.apk
```

编译目标只使用已核验独立试点 v2 的当前公开签名证书、包名和 Activity；不接受其他版本或换签。试点不内嵌在 Pocket，候选不增加后台组件或新的 Android 权限。旧 APK 与默认入口保持原状。定向 UI 测试在无默认路由、无反向映射的独立 Android 模拟器验证应用跳转和资料隔离，不重新启动 Wi-Fi 现场服务；真正「电脑关机＋手机走移动网」仍需另外的主机与授权私网。
