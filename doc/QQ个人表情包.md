# QQ 个人表情包：准备、导入与撤回

这是机主使用的本地命令，不连接 QQ、不调用模型、不改自动媒体、语音、主动或云计费开关。它不会收集聊天软件里的全部表情。**先选一张明确愿意经 QQ 发回自己的静态图片**；导入 TTS 或 Live2D 目录、动画、URL、压缩包、文件夹及通配符均不支持。

## 1. 在自己的电脑准备一张图

从含这版代码的 Amadeus 项目根目录执行下例（路径是示例，换成实际的绝对路径）：

```powershell
python -m tools.qq_stickers179 prepare "D:\Pictures\打招呼.jpg" "D:\Pictures\qq-hello-clean.png"
```

`prepare` 不需要 QQ 凭据，不上传，输出文件必须尚不存在。它只保留重新编码的静态像素，剥离文件内的 EXIF、注释、作者等数据，不会擦掉图中本身可见的水印、文字、脸或定位线索。可先自己看一眼输出图。原图不动。若要在 ECS 使用，只需将**自行选定的这一张干净 PNG**通过自己的可信文件传输方式放入 ECS 私有暂存目录；本工具不会替你上传。

每张输入及输出上限 2 MiB，单边最多 2048 像素，总计不超过 1,048,576 像素，例如 1024×1024。普通 8 位非交错灰度、RGB、RGBA PNG 不依赖 Pillow；JPEG、透明调色板或交错 PNG 可用已经安装的 Pillow 转换。工具不会安装依赖。若服务器没有 Pillow，先在 Windows 准备干净 PNG，或在图片编辑器中另存为符合上述限制的 RGB/RGBA PNG。动画请自己选一帧，不自动抽取。

## 2. 导入到部署所在机器

在该机**已部署同版代码**的目录执行。示例中两个变量必须由机主指向现有的、正确配对的 QQ 私有状态与运行配置目录；不要用 Web 主库、角色素材目录、生产口令本身或 AppSecret 代替。POSIX 两目录须为私有（如 0700），以既有目录所有者身份操作；不要通过放宽权限来绕过拒绝。

```sh
# 先设置 QQ_STATE、QQ_CREDENTIALS 为既有的绝对目录；以下路径及 ID 仅为例子
python3 -m tools.qq_stickers179 --state "$QQ_STATE" --credentials "$QQ_CREDENTIALS" list
python3 -m tools.qq_stickers179 --state "$QQ_STATE" --credentials "$QQ_CREDENTIALS" add happy_wave /private/staging/qq-hello-clean.png --label "开心，打招呼"
python3 -m tools.qq_stickers179 --state "$QQ_STATE" --credentials "$QQ_CREDENTIALS" describe happy_wave "打招呼或欢迎"
```

最多 32 个 ID。ID 以小写英文字母开头，后续可用小写英字、数字、下划线或连字符，总长最多 32。**取有意义的 ID**（如 `happy_wave`、`shy_laugh`）；模型只得到获准的 ID 列表，不会看到文件、原名、路径或机主自由填写的中文说明。说明仅供本机查看。重复 ID 不覆盖，必须先撤回或换一个 ID。无素材时列表为空，模型不能凭空指定素材。

新图片独立写入 `QQ_STATE/qq-stickers/`（随机文件名），`stickers.json` 只存 ID→文件名，`sticker-labels.json` 只存本机说明。不扫描来源目录，不读取 AppSecret，也不会启动或重启进程。支持的导入方式限定普通文件；软链接、硬链接、网络路径和含 Live2D 的位置不作为输入。目前不能从已被另存的图像像素判断素材来源，机主应自己确认选择。

## 3. 模型自选与固定映射是两种用法

- **模型自选**：由机主另行决定是否通过 QQ 控制工具开启 `auto-media-on`。只有运行时授权、提示选中有效 ID 和发送限制均允许时，才可能附一张图，不保证每轮都发。添加图片不会擅自开启此模式；不需要为每个 ID 预建一个表情映射。
- **传统固定映射**：需要“某个已知表情通常用哪张图”时才使用，例如 `map joy happy_wave`。最多十项，更新同一表情只替换该项：
  
```sh
python3 -m tools.qq_stickers179 --state "$QQ_STATE" --credentials "$QQ_CREDENTIALS" map joy happy_wave
python3 -m tools.qq_stickers179 --state "$QQ_STATE" --credentials "$QQ_CREDENTIALS" unmap joy
```

`unmap` 只撤传统映射，不会撤回已导入的 ID。要让自动媒体也不能再选它，用 `remove`。

## 4. 生效、撤回和异常

```sh
python3 -m tools.qq_stickers179 --state "$QQ_STATE" --credentials "$QQ_CREDENTIALS" remove happy_wave
```

删除整个 ID，包括专用目录内的副本、关联固定映射及本机标签。**不删原图或已发到 QQ 的消息。** 旧库若有多个 ID 共用同一文件，会为幸存 ID 轮换干净副本，再删除旧文件。从旧目录现场重新取图会失败，但控制工具无法收回撤回前已读入内存、已开始上传或已送达的图片。重新导入同名 ID 会使用新文件，不会让旧进程重新获得授权。

导入、撤回、启停自动媒体及变更映射后，以独立授权的**受控 QQ 服务重启**重新加载；仅编辑本机标签无需重启。不把“状态已写”当成“已发 QQ 或实机通过”。不希望维护窗口内仍有旧图在途时，先按既有流程停用该渠道。多个操作共用非等待式 OS 锁，`catalog_busy` 时先等另一条机主命令结束，**不要删除锁文件**。原子替换是按文件而非跨目录的事务：撤回中断时重跑同一个 remove 清理残余索引；标签和未登记的孤立图不会被自动发现或发送。如报告索引错误先查私有目录与原文件，勿清空或重建已有配对。

现场试发会经过腾讯官方媒体上传及 C2C 消息通道，和离线导入是两件事。版本、目录、机主授权、单次试发范围未确认时只做离线准备。关联：[QQ 通讯渠道设计](QQ通讯渠道设计.md)。
