# Android 客户端设计

## 独立离线应用

在 Android 11 以上的 ARM64 手机上安装 `build/Amadeus-Pocket.apk`，打开「Amadeus · 离线」。包约 526 MB，首次运行另需约 500 MB 模型空间，建议为安装和首次解包预留至少 1.5 GB。可通过系统安装器安装，也可在授权调试后运行 `adb -d install -r build/Amadeus-Pocket.apk`。安装完成后无需 USB、电脑服务、账号或网络。应用没有申请任何 Android 权限。

首屏显示准备状态。完成后输入文字，点击「发送」，生成中同一按钮变为「停止」。停止或退到后台会取消本轮，未完成的问答不写入历史。普通模式保留最近 30 轮，每次推理至多读入最近 5 轮且只取能放入上下文的完整连续记录。输入上限 480 个 UTF-8 字节，回复最多生成 128 个词元，长回复可能截断。小模型可能答错、混用语言，不会打开工具、替你执行或同步日程。

点击「私密」后开启空白上下文，不读取普通历史，返回普通或离开页面时清除私密草稿和会话。「清空」经确认只删除当前模式。普通记录在应用内部目录，以 Android Keystore 中的密钥和 AES-GCM 保存；清空时删除记录与相应密钥。卸载或清除应用数据后没有服务器副本可供找回。键盘及系统级行为不由本应用控制。

这是独立应用 org.amadeus.pocket，不会把普通或私密内容带进电脑、USB 联机版或其他应用。若要使用电脑记忆、固定声和动态口型，请打开下面的 USB 版。两者可同时安装。端侧模型、构建步骤及回退见 [ADR 0007](adr/0007-手机端侧推理.md)。

## USB 联机试用

联机应用为 org.amadeus.link，独立于原零权限预览。只在可信手机和电脑之间使用。开启 USB 调试会让已授权电脑具有调试能力，用完可在手机开发者选项中撤销授权并关闭调试。应用只申请 INTERNET，无相机、麦克风和存储权限。连接码与消息经 USB 调试通道传输，没有应用层 TLS。不要将端口暴露到局域网或公网。见[接入决定](adr/0006-手机USB接入.md)。

1. 关闭其他 Amadeus 客户端。准备已安装 Gemma 和 F1 的电脑。联机 APK 是本机调试签名，首次将 `build/Amadeus-Link.apk` 安装到 Android 11 以上的 ARM64 手机。若用 SDK 安装，只连接一台可信手机，手动开启 USB 调试并核对电脑授权后，在仓库根的 PowerShell 运行下面第一条命令。第二条命令仅用于重新构建 APK。

```powershell
& "D:\Code\AndroidSDK\platform-tools\adb.exe" -d install -r build/Amadeus-Link.apk
python tools/build_android_preview.py --link --sdk "D:\Code\AndroidSDK" --studio "D:\Code\Android Studio"
```

2. 保持 USB 连接，双击 [Amadeus-Link.cmd](../Amadeus-Link.cmd)。该入口使用 ADB reverse 建立双端回环端口 38194，启动本机 Gemma，已有映射不覆盖。电脑点「手机」，在手机的 Amadeus · USB 输入 16 位连接码，点「连接」。连接码只给这台手机使用，电脑程序退出后失效。
3. 在电脑说「明天有面试」，手机出现日程后紧接着发「改到后天」。电脑打开「记忆 → 近期安排」查修订。也能在手机发送普通问题，等待电脑的双语回复。模型首次加载可能较慢。点「朗读最新首句」会接管电脑的语音输出，播放由电脑合成的 F1 日语，角色在手机本地渲染。停止后不会自动重播。
4. 手机切后台、断连或电脑进入私密时停播并清空同步视图。离线草稿仅在当前页面内存，断线时已送到电脑的请求可能继续完成。重连后先核对记录，未发送内容需手动确认。普通对话长期保存在电脑本机，电脑删除后手机按新快照替换内容。没有手机端持久聊天数据库。
5. 正常关闭启动器中的桌面窗口会尝试清理映射。意外退出后仅在确定是本程序留下的映射时，执行 `adb -d reverse --remove tcp:38194`。若电脑重启、手机拔线或映射被移除，请重新运行启动器。未连接手机时原有入口不受影响。

当前支持一台电脑和一台手机同时在线。移动网络、无电脑独立对话、长历史离线缓存和真我设备验收仍待完成。后文的云端、通话和多种窗口形态是设计目标。

## 已验证的共享控制接口

### 首次构建工具选择

仅供本地 Android 样机编译。使用设备上已接受的 Android SDK 许可。项目的 Gradle 配置版本依据见 [AGP 9.0.1 兼容表](https://developer.android.com/build/releases/agp-9-0-0-release-notes) 和 [Kotlin 内置支持](https://developer.android.com/build/migrate-to-built-in-kotlin)。本次用离线命令行工具直接构建，未验证 Android Studio 的 Gradle 同步。

|工具|用途与许可|离线路径及实测状态|
|---|---|---|
|Android SDK 36、Build Tools 36.0.0、NDK 28.2.13676358|平台接口、APK 构建和 ARM64 共享库。[SDK 许可](https://developer.android.com/studio)与各包随附许可|现有 SDK 包含 API 37 和 Build Tools。API 36、NDK r28c 和 CMake 单独解压在项目 build/android-tools，保留原 SDK。|
|Gradle 9.1.0、AGP 9.0.1|项目构建脚本与 Kotlin 编译，开源部分 Apache 2.0，另核对各分发包附带声明|离线脚本取 Gradle 发行包中的 Kotlin 2.2.0 编译器和标准库，避免 IDE 插件 Kotlin 2.4.0 与 D8 元数据不兼容。|
|JBR 25、CMake 3.22.1|编译 Java 17 字节码与原生库。OpenJDK GPLv2 加 Classpath Exception，CMake BSD 三条款|使用 Android Studio 自带 JBR 与项目内的 CMake、Ninja。|

[Java JNI 入口](../clients/android/motion/src/main/java/org/amadeus/motion/NativeMotion.java)可供 Kotlin 调用。[播放门控](../clients/android/motion/src/main/java/org/amadeus/motion/PlaybackGate.java)在每个会话中串行处理授权代次、轮次、进度和停止，仅接收已验证的协调端决定。换机先封存旧轮次，重复使用旧编号、下降进度、跨设备和越界进度均拒绝。没有收到新进度时保持闭口。只有进度输入和表现控制，无真实设备发现、网络认证或远程服务。

Windows 在已设置 JAVA_HOME 的 JDK 26.0.1 与 MinGW GCC 15.1.0 下运行 `python -m research.clients.jni_replay`。该命令构建桌面测试 DLL，将 16 kHz 合成输入分别送入 Python 桌面桥与 Java JNI 桥，逐毫秒核对姿态。首次实测 10,000 个浮点值最大误差 0。安卓 CMake 入口在 [native/performance](../native/performance/CMakeLists.txt)。未测量真我设备。

### 本机离线复建

本工作区保留本机工具缓存与 F1 合成样本。运行 `python tools/build_android_preview.py --sdk "D:\Code\AndroidSDK" --studio "D:\Code\Android Studio"`。输出 build/Amadeus-Preview.apk，使用本地调试签名，仅供私用。首版仅含 ARM64 原创机器人、固定日语问候、中文字幕与停止按钮，退入后台停播。无对话服务、跨端连接、麦克风或相机权限。已准备[包检查工具](../tools/check_android.py)，运行时仍需实机验证。

真我 Neo7 SE 为首台目标手机。P0 使用 Kotlin 管理界面、权限与音频会话，JNI 按批传递控制事件，C++ 共享表现逻辑，OpenGL ES 绘制。具体系统版本、可用内存、GMS 与厂商推送可达性留待真机核验。依据见[渲染与端侧选型](../research/clients/渲染与端侧选型.md)。

## 用户路径

1. 启动读取本机近期缓存并同步，默认不采集。主页面可进入文字、视频通话和共享入口。桌面小组件只呈现状态及快捷操作，锁屏默认隐藏消息正文。
2. 手机发现 PC 正在通话时，选择旁观或接管。接管先向协调者申请更高代次，旧主机停止播音与口型。新设备用新轮次续播，蓝牙切换只更新本地路由。跨设备看 PC 屏幕仍须明确授权该采集源。
3. 网络从 Wi-Fi 切换至移动数据时先恢复控制连接，递交最后确认事件和游标，再重新协商媒体。默认只传音频、字幕和控制事件，角色在手机本地渲染。视觉按次请求，上传前显示预估流量与选区。
4. PC 不可达时优先端侧语音或预算内云服务，均不可用时保留文字和静态状态。完全离线允许查看已缓存内容和编写草稿，发出前再次确认。离线没有实际回答时不记录虚构对话。
5. 通话可转[画中画](https://developer.android.com/design/ui/mobile/guides/home-screen/picture-in-picture)，保留挂断和静音。独立悬浮窗只在有明确需求时引导授予[特殊权限](https://developer.android.com/reference/android/provider/Settings#ACTION_MANAGE_OVERLAY_PERMISSION)。拒绝后继续使用应用内窗口。通过分享面板导入的文件先展示预览与保存范围。

## 权限和降级

| 场景 | 处理规则 |
|---|---|
| 麦克风、摄像头 | 用户进入可见界面后按需申请。语音接听不默认开启摄像头。后台延续通话按系统版本声明对应[前台服务类型](https://developer.android.com/develop/background-work/services/fgs/service-types)，并遵守使用期间权限限制。禁止用后台推送静默启动录音 |
| 屏幕共享 | 遵循 [MediaProjection](https://developer.android.com/media/grow/media-projection)。面向 Android 14+ 时每次投屏单独申请，不能复用授权令牌。先取得同意，启动对应前台服务再取得投屏对象。注册停止回调，回收虚拟显示和图像缓冲。恢复进程后不得自动重开 |
| 主动来电 | 使用含接听动作的通知，用户点击后才开始会话。处理 [Android 13 通知权限](https://developer.android.com/about/versions/13/behavior-changes-all)和 [Android 14 全屏通知限制](https://developer.android.com/about/versions/14/behavior-changes-14)。不依赖强制唤醒屏幕。拒绝通知时保留应用内消息 |
| 免手唤醒 | 默认关闭。只在用户主动开启且系统允许的会话中运行本地检测，明确显示停止键。不能保证系统休眠期间仍可唤醒 |
| 设备操作 | 基线使用系统 Intent、分享面板与用户确认。应用间控制能力逐项验证，拒绝权限不阻断普通交流 |

后台推送须在真机分别验证蜂窝网络、系统省电、锁屏与 [Doze](https://developer.android.com/training/monitoring-device-state/doze-standby)。不依赖常驻 WebSocket 实现可靠唤醒。未有可达通道时，下一次前台同步按事件 ID 去重，已过期来电仅进入记录。

## 真机早期验证

- **ABI 与安装**。优先 arm64-v8a，锁定 NDK、Gradle、JDK 和 SDK 版本。依据 [16 KB 页兼容指南](https://developer.android.com/guide/practices/page-sizes)核查所有第三方原生库和 APK 对齐。分别检查设备页大小与可安装性。
- **音频**。参考 [Android NDK 音频指南](https://developer.android.com/ndk/guides/audio/)测试 Oboe 与平台音频路径。分别记录听筒、扬声器、蓝牙的延迟、回声与欠载。[Android 15 音频焦点规则](https://developer.android.com/reference/android/media/AudioManager)纳入测试。电话抢占后暂停，重新获得许可后才恢复。
- **资源**。Surface 销毁时释放渲染资源，音频服务独立存续。恢复后从当前音频游标重建口型。目标前台 60 FPS，画中画 30 FPS，隐藏时停止绘制。根据[热状态](https://developer.android.com/games/optimize/adpf/thermal)、丢音与帧时依次减少物理频率、像素和本地推理。持续降温后再升档。
- **验证矩阵**。完成 PC 在线与离线、移动数据与弱网、锁屏与旋转、授权与撤销的组合，至少覆盖一次通话中断网、耳机断连、拒绝通知和投屏被系统结束。合格要求无重复播音、无权限外采集、无重复写入、所有降级可见。报告 15 分钟耗电、上下行流量与温升。尚无实机数据。
