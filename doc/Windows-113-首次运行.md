# Windows .113 试用：首次运行先确认模型登记

.113 是代码试用包，**不含 Gemma 权重、F1 文件或 Live2D 素材**。管理器的 `launch smoke` 通过只表明 Python、Tk、安装与隔离资料可以运行。它使用合成回答，不代表已装 Gemma；`launch check`（含 `--material-root`）也不验证服务中的模型登记。

## 先看哪一步缺了

有当前仓库时，在项目根运行这条只读命令（**它不是 .113 ZIP 的成员**）：

```powershell
py -3 -B -X utf8 -m research.clients.windows_trial_first_run
```

它只向固定的 `127.0.0.1:11434` 读取服务版本与登记，查找 `gemma4:12b-it-q4_K_M`。不读取个人模型目录、不显示其他模型名、不提交提示词，也不启动服务、下载、卸载模型或改配置。

| 结果 | 含义与下一步 |
|---|---|
| `target_listed`，退出 0 | 已登记准确模型。可按 [.113 交付说明](archive/handoff/2026-12-21-69-windows-unified-trial.md) 用同一安装根启动 Gemma 文本试用。首次真实提问仍可能加载模型。 |
| `catalogue_empty` 或 `target_not_listed`，退出 2 | 当前服务未登记目标。先区分默认模型仓和已有自定义模型仓，不把磁盘有文件当成已登记，也不要直接重下、搬文件或强行重启。 |
| `service_unreachable`、`service_unverified` 或 `catalogue_unverified`，退出 3 | 未核实当前服务与模型。不要用这个状态判断权重丢失；可先使用 `launch smoke` 或 `launch mock`，再按既有本机设置核对。 |

已登记后若明确想打开文本试用，在解压目录用安装时同一个 `$trial`，而不是普通应用数据目录：

```powershell
py -3 -I -B -X utf8 ./Amadeus-Manager-0.1.0-preview.113.pyz --root $trial launch gemma
```

## 为什么 D 盘有权重，安装版还是找不到？

安装版 `launch gemma` 与 `launch live2d` 都连固定的本机 11434。即便从 PowerShell 给管理器设置 `OLLAMA_MODELS`，也不会追溯改变已经运行的 11434 实例。另一个端口能答复，不代表安装版会改连它。若手头服务目前展示空表、且仓库日用入口本就配置了自己的本机模型仓，可继续用原 `Amadeus-Live2D.cmd` 而不更换安装；它与 .113 并非同一启动路径。此说明不要求搬权重、触碰全局环境或停掉他人的推理进程。

模型登记和角色资源是两次检查。要体验安装版 Live2D，已有模型登记后仍需要 [本机固定素材与独立角色预览](Windows-preview-release.md#已安装的本机素材预览)，应按实际同版管理器替换文档中用于示例的版本。要避免运行真实模型时，不要把 `launch live2d-verify` 当只读预检，它在通过安全检查后可能提交一次真实合成问题。以上不算实际声学或长会话验收。
