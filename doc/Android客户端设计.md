# Android 客户端设计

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
