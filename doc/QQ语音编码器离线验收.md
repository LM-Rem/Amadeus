# QQ 语音：离线编码器候选与本机验收

QQ 文本和表情不需要语音依赖。只有启用 QQ 语音并取得对应 TTS 授权时，才把**当前这一句话的声音**转成腾讯 SILK；不导出声音模型、角色包或历史音频。编码器不可用时先跳过合成，保留正常文字，不退回付费 TTS，也不将 WAV 改扩展名上传。

## 可选环境

- 已离线实测 Ubuntu 26.04 x86_64、普通 CPython 3.14.4（非 free-threaded）；与当前 ECS 的系统、架构和 Python 大版本对齐，**非实际 ECS 部署**。
- [固定哈希依赖清单](../requirements-qq-silk-linux314.txt)：[silk-python 0.2.9](https://pypi.org/project/silk-python/0.2.9/)（Python 引入名为 pysilk）、[cffi 2.0.0](https://pypi.org/project/cffi/2.0.0/) 与 [pycparser 2.23](https://pypi.org/project/pycparser/2.23/)。三个公开 wheel 共 810,507 字节，不是模型，不访问 QQ，不需要 GPU；不带入主服务基础依赖或被冻结的升级包。
- 上游将 silk-python 标为 BSD、cffi 是 MIT、pycparser 是 BSD；SILK [底层组件声明](https://github.com/kn007/silk-v3-decoder/blob/master/silk/src/SKP_Silk_encode_frame_FIX.c)另有版权和许可说明。当前仅自用装配，wheel 保持原件并仅存放于已忽略的本机构建目录。若后续再分发，应单独核对上游 NOTICE/许可，不把用户版权素材放进此目录。

## 重现（不接平台、不用真实语音）

1. 已在构建机准备好 `build/qq-codec168/linux314-x86_64/` 中的三个 wheel。在已有该目录的机器，直接跳到第 2 步。只有需要重新准备依赖时，才在有网络的**构建机**于仓库根执行；这是手动步骤，不由机器人启动时执行：

   ```text
   python -m pip --isolated --disable-pip-version-check --no-cache-dir download --index-url https://pypi.org/simple --only-binary=:all: --require-hashes --implementation cp --python-version 3.14 --abi cp314 --platform manylinux2014_x86_64 -r requirements-qq-silk-linux314.txt -d build/qq-codec168/linux314-x86_64
   ```

2. 在上述 Linux 环境的仓库根运行[无网络验收脚本](../research/clients/qq_media_codec_smoke.py)。**不要求系统安装 pip/venv**；它先校验三个 wheel 的 SHA-256，再解包到新建临时目录，验证结束即清理。它不启动服务，不播放声音，不传输音频。

   ```sh
   python3 -I -S -B research/clients/qq_media_codec_smoke.py --wheels build/qq-codec168/linux314-x86_64
   ```

   通过时输出 `native_codec_ok`。合成信号前后两段有不同音高，分别用 16、24、44.1 kHz 送入项目真实的 WAV→SILK 适配，再用原生解码器解回 PCM。每次输入 1,010 ms，末尾补齐 20 ms 包边界后解出 1,020 ms、51 包、24 kHz 下 24,480 帧；程序同时核对两个时间点的主频。44.1 kHz 不能原样交给此版本编码器，适配器先升采样到 48 kHz。原始测试音、编码结果和解码结果均只留内存。

3. 将来若单独批准部署，请先确认 QQ 工作进程使用**专用、可回滚且已有 pip 的虚拟环境**；只将依赖装入该专用环境。不要对系统 Python 使用 sudo pip 或 --break-system-packages。下面是获批后的离线安装格式，不是本轮已执行操作：

   ```sh
   /path/to/qq-venv/bin/python -m pip --isolated --disable-pip-version-check --no-cache-dir install --no-index --only-binary=:all: --require-hashes --find-links build/qq-codec168/linux314-x86_64 -r requirements-qq-silk-linux314.txt
   ```

   如果没有具备 pip 的专用环境，先停在第 2 步。恢复文字模式只需关闭 QQ 语音，无需动主库或角色资源。

## 验收边界

- [QQ C2C 文件上传接口](https://bot.q.qq.com/wiki/develop/api-v2/autogen/api/v2_users_user_openid_files.post.html)明确标注 SILK。当前模块只接受标准单声道 PCM16 或项目自己的同格式 WAV，本轮不引入任意文件解码入口。SILK 解码**只用于离线验收**，只处理脚本自身刚刚编码的音频。
- 通过此测试表示本机构建候选能生成并解码腾讯 SILK 文件，**不等于**官方 Bot 已开通、真实客户语音条可播或主观音质已验收。平台凭据、主动消息权限、真实语音听感、ECS 资源使用仍各自另验。
- 代码：[媒体适配](../amadeus/qq_media.py)、[离线专项测试](../tests/test_qq_media168.py)；上下文：[QQ 通讯渠道设计](QQ通讯渠道设计.md)、[#168 交接](handoff/2026-12-23-168-qq-media.md)。