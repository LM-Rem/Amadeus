"""Read-only, bounded inventory; never initialize models, controller or devices."""
from dataclasses import dataclass
from importlib.util import find_spec

from . import avatar, kurisu_voice_worker, motion, speech


_FIXED = ("onnx/duration_predictor.onnx","onnx/text_encoder.onnx","onnx/vector_estimator.onnx",
          "onnx/vocoder.onnx","onnx/tts.json","onnx/unicode_indexer.json")
_WEB = ("index.html","viewer.js","viewer.css","runtime-config.js")
_DEFAULT_ASR = object()


@dataclass(frozen=True)
class Dependencies:
    lines: tuple[str, ...]
    checks: tuple[tuple[str, bool], ...] = ()


def _files(root, names):
    try:
        return all((p := root / n).is_file() and p.stat().st_size > 0 for n in names)
    except OSError:
        return False


def _packages(*names):
    try:
        return all(find_spec(name) is not None for name in names)
    except (ImportError, OSError, ValueError):
        return False


def inspect_dependencies(style, qwen, live2d, *, root=avatar.ROOT, packages=_packages,
                         browser=avatar.find_browser, verify=avatar.verified, asr_root=_DEFAULT_ASR):
    lines, checks = [], []
    fixed_ok = False
    if not packages("supertonic","onnxruntime","sounddevice"):
        fixed = "缺少固定声或播放依赖：在项目环境按《语音依赖记录》安装 requirements-voice.txt。"
    elif style not in speech.VOICES or not _files(root/"models/supertonic-3", (*_FIXED,f"voice_styles/{style}.json")):
        fixed = "模型或所选音色文件缺失：按《语音依赖记录》补齐本机 Supertonic-3 文件。"
    else:
        fixed = "模型与所选音色文件存在；未加载或实播。"
        fixed_ok = True
    if qwen is not None:
        cpu = root / ("build/kurisu-pilot/ov-stable/cpu" if qwen == "pilot" else "build/kurisu-ov-cpu")
        cpu_ok = (_files(cpu,("amadeus-runtime.json", *kurisu_voice_worker.REQUIRED))
                  and _files(root/"build/kurisu-runtime",("openvino_genai/__init__.py","psutil/__init__.py")))
        checks.append(("kurisu_cpu",cpu_ok))
        if cpu_ok:
            lines.append("所选 Kurisu CPU 包文件存在；本次未验大模型摘要或启动。")
        else:
            lines.append("所选 Kurisu CPU 包或运行依赖不齐；按本机试听/复建文档补齐，或改用默认入口。")
    lines.append(f"{'备用' if qwen else '固定'}声 {style}：{fixed}")
    checks.append(("fixed_voice",fixed_ok))
    asr_ok = False
    directory = root/"models/sensevoice" if asr_root is _DEFAULT_ASR else asr_root
    if directory is None:
        asr = "此试用未启用本机转写；可直接键入。请按预览说明显式提供已核对的识别素材。"
    elif not packages("sherpa_onnx","sounddevice"):
        asr = "转写或录音依赖缺少：按《语音依赖记录》安装 requirements-voice.txt。"
    elif not _files(directory,("model.int8.onnx","tokens.txt")):
        asr = "转写模型或词表缺失：按《语音依赖记录》补齐本机 SenseVoice 文件。"
    else:
        asr = "转写模型、词表及依赖存在。"
        asr_ok = True
    lines.append("SenseVoice："+asr+"未检查麦克风设备。")
    checks.append(("sensevoice",asr_ok))
    if not live2d:
        return Dependencies(tuple(lines),tuple(checks))
    dll_ok = _files(root/"build",(motion.LIBRARY.name,))
    checks.append(("controller",dll_ok))
    lines.append("表现控制器："+("DLL 存在；未重新加载。" if dll_ok
                else "DLL 缺失：用本机工具链运行 python tools/build_motion.py，重启后才会生效。"))
    try:
        browser()
    except (OSError, ValueError):
        checks.append(("browser",False))
        lines.append("角色浏览器：未找到支持的本机 Edge 或 Chrome；安装后重启客户端。")
    else:
        checks.append(("browser",True))
        lines.append("角色浏览器：找到 Edge 或 Chrome；未试启或验证画面。")
    web = _files(root/"clients/live2d",_WEB)
    checks.append(("web",web))
    if not web:
        lines.append("角色页面：项目文件不齐；核对 clients/live2d。")
    for label, folder, manifest in (
        ("渲染库", "runtime", avatar.RUNTIME), ("角色资源", "kurisu", avatar.KURISU),
    ):
        verified = False
        try:
            for name, digest in manifest.items():
                verify(root/"assets/live2d"/folder/name,digest)
        except FileNotFoundError:
            state = "缺失；按 Live2D 使用说明恢复本机已核对的文件。"
        except OSError:
            state = "不可读；请核对本机文件访问权限。"
        except ValueError:
            state = "大小或摘要不符；按 Live2D 使用说明恢复同版本文件，不自动覆盖。"
        else:
            state = "摘要通过。"
            verified = True
        checks.append((folder,verified))
        lines.append(label+"："+state)
    return Dependencies(tuple(lines),tuple(checks))
