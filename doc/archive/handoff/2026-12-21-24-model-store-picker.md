# 2026-12-21 · Windows 预览模型仓图形选择

状态：已完成

## 任务与基线

- feat/plan-history，1832260，暂存为空，保留当前工作区及其他代理。承接 [#76 首次运行](2026-12-21-76-windows-first-run.md)、[#77 显式选路](2026-12-21-77-installed-model-store.md)、[#78 保存目录](2026-12-21-78-install-model-default.md) 与 [冻结 .116](2026-12-21-31-windows-usability-preview.md)。共享索引由 #25 单写。
- 只减轻已有本机模型仓的路径输入负担；不触真实目录、设备、模型、系统环境、日常资料、窗口业务源、肖像或候选包。

## 改动与决定

- 在 [现行独立试用管理器](../../../amadeus/windows_release.py) 新增显式 `model-store choose`。只有所选试用根与已激活、支持的完整版本合规，才打开文件夹选择窗；再次明确确认路径与安装根后才保存。在已有锁内复核活跃版本和所选路径后再原子保存，确保弹窗期间切版不写入旧授权。取消、错误、旧版及设定回退语义不变，既有 CLI 保持。同步 [发行指南](../../Windows-preview-release.md#已有模型仓只选一次后续预览源码)。

## 验证与限制

- [六项实窗回归](../../../tests/test_windows_model_store_picker.py)，Windows 原生隐藏 Tk 配合替代目录及确认对话框。明确确认前旧配置字节未改，选择的是显示的合成本机目录；其他安装根仍为空。目录取消 / 确认取消、不合法目录（含普通档案与安装根）、未激活、旧版、篡改版本、确认期间切版、无 Tk 都保持旧值。无新增设置格式、扫描、模型启动、服务连接或用户档案访问。
- 本机专项 `python -B -X utf8 -m unittest tests.test_windows_model_store_picker tests.test_windows_install_model_default tests.test_windows_installed_model_store tests.test_windows_daily_candidate -v`：20/20 通过，`build/model-store-picker-24.log`。真实冻结 .116 外包按原 SHA 校对；真实 .107 内包和管理器再过原生产固定摘要。未生成新 ZIP 或更改任何历史发布验收；Git 差异均过。本线不重复整仓，#25 统一回归及索引。

## 断点与下一步

- 现行发行源码已验证；冻结 .116 没有 choose 这一新命令。可待后续独立候选再把图形选择带入试用，不影响既有 CLI 路径、当前安装或用户资料。无用户必做操作。
