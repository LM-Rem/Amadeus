"""Rebuild the ignored CPU profile from the existing 12 Hz checkpoint, offline."""
from hashlib import sha256, file_digest
import json
import os
from pathlib import Path
import shutil
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from amadeus.kurisu_voice_worker import DEPS, MODEL, REQUIRED, validate_model

SOURCE = ROOT / "assets" / "Makise_Kurisu_Qwen3_TTS"
RAW_EXPORT = ROOT / "build" / "kurisu-ov-export"
EXPORT_TORCH = ROOT / "build" / "kurisu-export-torch"

PATCH = {
    "qwen_tts/core/__init__.py": (
        "1b380d9de843b6d585d938c339d066136567ca7125412674234204af4386679e",
        "c3d2f2f28cae7a0ec4d8dd8251470c8871acd2bf143d2fc239fcfbe8f2938497",
        (
            ("from .tokenizer_25hz.configuration_qwen3_tts_tokenizer_v1 import Qwen3TTSTokenizerV1Config\n", ""),
            ("from .tokenizer_25hz.modeling_qwen3_tts_tokenizer_v1 import Qwen3TTSTokenizerV1Model\n", ""),
        ),
    ),
    "qwen_tts/inference/qwen3_tts_tokenizer.py": (
        "ac2d855022a1bd21d33ab7b267ec952eef71f81d3f8d969a306139ff1a929515",
        "4ac0307ea79d846a90e66d2a200a8eb5378e64179038384c6b019a8325769eda",
        tuple((l+"\n", "") for l in (
            "    Qwen3TTSTokenizerV1Config,",
            "    Qwen3TTSTokenizerV1Model,",
            '        AutoConfig.register("qwen3_tts_tokenizer_25hz", Qwen3TTSTokenizerV1Config)',
            "        AutoModel.register(Qwen3TTSTokenizerV1Config, Qwen3TTSTokenizerV1Model)",
        )),
    ),
    "qwen_tts/core/models/modeling_qwen3_tts.py": (
        "25c42656bcf810f06ef6bc1839bd7083f3c8cfedac3a147c4060b4262b1c96a0",
        "1f1958139650041a761c623a41d06e21bd5c5c8a307d15a01d57f62f3315dafd",
        (("from librosa.filters import mel as librosa_mel_fn\n", ""),
         ("    mel = librosa_mel_fn(", "    from librosa.filters import mel as librosa_mel_fn\n    mel = librosa_mel_fn(")),
    ),
}


def patch_fixed_runtime():
    """The local 12 Hz custom-voice graph never imports 25 Hz or reference audio analysis."""
    for name, (base, ready, changes) in PATCH.items():
        path = (DEPS / name).resolve(strict=True)
        if not path.is_relative_to(DEPS):
            raise ValueError("运行包路径越界")
        data = path.read_bytes()
        got = sha256(data).hexdigest()
        if got == ready:
            continue
        if got != base:
            raise ValueError("官方 Qwen 0.1.1 本机文件不符合固定摘要")
        for before, after in changes:
            key = before.encode()
            if data.count(key) != 1:
                raise ValueError("运行包内容不符")
            data = data.replace(key, after.encode())
        if sha256(data).hexdigest() != ready:
            raise ValueError("运行包补丁校验不符")
        path.write_bytes(data)


def validated_pack():
    source = SOURCE.resolve(strict=True)
    if source != SOURCE or source.parent != ROOT / "assets":
        raise ValueError("模型路径不符")
    pairs = ((source, "qwen3_tts", "BF16", 404),
             (source / "speech_tokenizer", "qwen3_tts_tokenizer_12hz", "F32", 496))
    for folder, kind, dtype, expected in pairs:
        if folder.resolve() != folder:
            raise ValueError("模型文件夹不能是外部链接")
        c = json.loads((folder / "config.json").read_text("utf-8"))
        if c.get("model_type") != kind or c.get("auto_map"):
            raise ValueError("不是受支持的本机 12Hz 音色配置")
        for config in folder.glob("*config.json"):
            if config.resolve() != config or json.loads(config.read_text("utf-8")).get("auto_map"):
                raise ValueError("配置不能加载远端代码")
        if any(p.suffix.lower() in (".bin", ".pt", ".pth", ".pkl", ".py") for p in folder.iterdir()):
            raise ValueError("模型目录不允许其他权重或程序")
        filename = folder / "model.safetensors"
        if filename.resolve() != filename:
            raise ValueError("权重路径不符")
        with filename.open("rb") as f:
            n = int.from_bytes(f.read(8), "little")
            if not 1 < n < 32*1024**2:
                raise ValueError("权重头无效")
            data = json.loads(f.read(n))
            t = sorted((tuple(x["data_offsets"]), x["dtype"]) for name, x in data.items() if name != "__metadata__")
            last = 0
            for (a, b), d in t:
                if a != last or b <= a or d != dtype:
                    raise ValueError("权重区间无效")
                last = b
            if len(t) != expected or last + n + 8 != filename.stat().st_size:
                raise ValueError("权重大小不符")
    if json.loads((source/"config.json").read_text("utf-8")).get("tts_model_type") != "custom_voice":
        raise ValueError("需要已有 CustomVoice 音色")
    return source


def main():
    if MODEL.exists() or RAW_EXPORT.exists():
        raise SystemExit("已存在本机产物，不自动覆盖。")
    source = validated_pack()
    os.environ.update(HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", HF_HUB_DISABLE_TELEMETRY="1",
                      OPENVINO_TELEMETRY_DISABLED="1", DO_NOT_TRACK="1", TOKENIZERS_PARALLELISM="false")
    sys.path[:0] = [str(EXPORT_TORCH), str(DEPS)]
    import psutil
    if psutil.virtual_memory().available < 13*1024**3:
        raise SystemExit("离线转换需要约 13 GiB 空闲系统内存。")
    patch_fixed_runtime()
    import torch
    if torch.__version__.split("+")[0] != "2.11.0" or not callable(torch.jit.trace):
        raise SystemExit("需要隔离目录中的 CPU Torch 2.11.0。")
    from qwen_tts import Qwen3TTSModel
    from optimum.exporters.openvino import main_export
    import nncf
    import openvino as ov
    torch.set_num_threads(6)
    torch.set_num_interop_threads(1)

    base = Qwen3TTSModel.from_pretrained.__func__
    def strict(cls, path, *args, **kwargs):
        if Path(path).resolve() != source:
            raise ValueError("禁止读取其他模型")
        kwargs.update(local_files_only=True, trust_remote_code=False, use_safetensors=True, weights_only=True)
        return base(cls, str(source), *args, **kwargs)
    Qwen3TTSModel.from_pretrained = classmethod(strict)
    main_export(str(source), output=RAW_EXPORT, task="text-to-audio", library_name="qwen3_tts",
                framework="pt", device="cpu", local_files_only=True, trust_remote_code=False,
                force_download=False, convert_tokenizer=True)
    MODEL.mkdir()
    compress = {"openvino_talker_model": dict(mode=nncf.CompressWeightsMode.INT4_ASYM, group_size=128, ratio=1.0),
                "openvino_code_predictor_model": dict(mode=nncf.CompressWeightsMode.INT8_ASYM)}
    core = ov.Core()
    for name in sorted(REQUIRED):
        src, dest = RAW_EXPORT/name, MODEL/name
        if Path(name).stem in compress:
            if src.suffix == ".xml":
                graph = core.read_model(str(src))
                graph = nncf.compress_weights(graph, **compress[src.stem])
                ov.save_model(graph, str(dest), compress_to_fp16=False)
        else:
            try:
                os.link(src,dest)
            except OSError:
                shutil.copyfile(src,dest)
    digests={}
    for n in sorted(REQUIRED):
        with (MODEL/n).open("rb") as f:
            digests[n] = file_digest(f,"sha256").hexdigest()
    with (MODEL / "amadeus-runtime.json").open("x",encoding="utf-8",newline="\n") as f:
        f.write(json.dumps({"profile":"ov-cpu-int4-int8-v1","sha256":digests},indent=2)+"\n")
    validate_model(MODEL)
    print("本机 CPU 音色包已构建。")


if __name__ == "__main__":
    main()
