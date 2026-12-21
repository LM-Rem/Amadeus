# 2026-12-21 · 视频测试夹具在 Tk 所属线程收尾

状态：已完成

## 任务与基线

- 原生子代理，feat/plan-history@1832260。承接 [#16 USB 握手](2026-12-21-16-usb-link-repair.md) 的整仓 Tcl_AsyncDelete。核对维护、交接、原日志和涉及的窗口/线程代码，保留并行工作，不改 Portrait、生产或固定包。
- [历史异常](../../../build/final-common-usb-link-16.log) 当时在视频用例宣布通过后、播放耐久启动阶段输出 `Variable.__del__`、`main thread is not in main loop` 和 `Tcl_AsyncDelete`。此耐久本身用模拟字幕、声卡和时钟，不创建 Tk，不能凭触发栈归罪生产播放线程。

## 改动与决定

- 仅修改 [合成视频夹具](../../../tests/test_video_panel.py)。撤下测试窗，关闭时只等待其自己的四个合成线程，然后在创建 Tk 的主线程销毁并回收。实际逻辑断言保留；补根窗、面板、StringVar 的弱引用断言，保证后续测试分配对象前已释放这些夹具引用。没有跨线程主动收集，不修改生产 VideoPanel 或 Speaker。
- USB 隐藏窗另有尚未定位的引用保留现象，本轮不改、不借此认定历史崩溃根因。与 [#13 安装转写](2026-12-21-13-installed-ptt-asr.md) 串行用主机；后续由其线接续，不重复整仓。

## 验证与限制

- 改前原邻接顺序 12/12（1.542 秒），未复现崩溃。确定性探针暂停本进程自动垃圾收集：视频四个线程均已返回，旧夹具的根窗、面板和 StringVar 仍可由弱引用访问，主线程收集后全部释放。这证明一个可收口的夹具生命周期缺口，不证明当时是哪一例留下 Tcl 引用。
- 改后 `python -B -X utf8 -X faulthandler -m unittest tests.test_usb_link_repair tests.test_video_input tests.test_video_panel tests.test_voice_endurance -v`：12/12，1.365 秒；先等待夹具的四个工作线程，弱引用完整释放，新旧业务断言均通过。
- #13 已退出，安静预检 CPU 8.2%/9.6%，378 个源码、测试和研究 Python 文件指纹仍与定向后的基线一致。唯一一次整仓 `python -B -X utf8 -X faulthandler -m unittest discover -s tests -v`：[日志](../../../build/final-common-tk-fixture-14.log) 726 项，725 通过、1 项平台专用跳过，91.838 秒、退出 0；原播放耐久位置通过，此次未复现 Tcl 崩溃。不是持续无崩证明，也不代替声学、实机或安装版回归。
- 文档、Git 工作区与暂存差异检查通过。未使用真正麦克风、扬声器、模型、GPU、真实资料或外部网络；整仓中既有协议样例只用隔离本机回环。

## 断点与下一步

- 已收尾，无待用户动作、不建议为了证明不可复现再重跑整仓。若将来出现同类错误，先保存 faulthandler 栈以及前置真实 Tk 夹具的对象归属；不默认改生产线程逻辑。
