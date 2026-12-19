"""Export a local 0.6B adapter to an independent trial CPU package, offline."""
import argparse
from hashlib import file_digest, sha256
import json
import os
from pathlib import Path
import shutil
import sys

from amadeus.kurisu_voice_worker import REQUIRED
from research.voice.kurisu_pilot import (
    activate_runtime, adapt, load, model_root, restore, wav, work_path,
)


def merge_export(qwen, base, target, torch, speaker, *, expect_adapter):
    from peft.tuners.lora.layer import LoraLayer
    from safetensors.torch import save_file

    decoder = qwen.model.talker.model
    layers = [(n, mod) for n, mod in decoder.named_modules() if isinstance(mod, LoraLayer)]
    if bool(layers) != expect_adapter:
        raise ValueError("Unexpected adapter layers in selected model")
    existing = 0
    with torch.no_grad():
        for name, module in layers:
            module.merge(safe_merge=True)
            prefix, leaf = name.rsplit(".", 1)
            setattr(decoder.get_submodule(prefix), leaf, module.get_base_layer())
            existing += 1
        cfg = json.loads((base / "config.json").read_text(encoding="utf-8"))
        speaker_id = 3000  # Official single-speaker 12Hz SFT uses a reserved row.
        codec = qwen.model.talker.get_input_embeddings().weight
        if speaker_id >= len(codec) or codec[speaker_id].numel() != speaker.numel():
            raise ValueError("Unsupported reserved speaker row")
        codec[speaker_id].copy_(speaker.reshape(-1).to(codec.dtype))
    cfg["tts_model_type"] = "custom_voice"
    cfg["talker_config"]["spk_id"] = {"pilot": speaker_id}
    cfg["talker_config"]["spk_is_dialect"] = {"pilot": False}

    target.mkdir(exist_ok=False)
    (target / "config.json").write_text(json.dumps(cfg, indent=2) + "\n", encoding="utf-8")
    from research.voice.kurisu_pilot import MODEL_FILES
    for name in MODEL_FILES:
        if name in {"config.json", "model.safetensors"}:
            continue
        dest = target / name
        dest.parent.mkdir(exist_ok=True)
        try:
            os.link(base / name, dest)
        except OSError:
            shutil.copyfile(base / name, dest)
    weights = {k: v.detach().to("cpu", dtype=torch.bfloat16).contiguous().clone()
               if v.is_floating_point() else v.detach().cpu().contiguous().clone()
               for k, v in qwen.model.state_dict().items()
               if not k.startswith("speaker_encoder.")}
    if any("lora_" in k for k in weights):
        raise ValueError("Expected actual adapter merge")
    save_file(weights, str(target / "model.safetensors"))
    return existing


def export(raw, out, source):
    import openvino as ov
    import nncf
    from optimum.exporters.openvino import main_export
    from qwen_tts import Qwen3TTSModel
    from tools.prepare_kurisu_cpu import patch_fixed_runtime

    patch_fixed_runtime()
    base_load = Qwen3TTSModel.from_pretrained.__func__

    def strict(cls, path, *args, **kwargs):
        if Path(path).resolve() != source:
            raise ValueError("Unexpected CPU export model path")
        kwargs.update(local_files_only=True, trust_remote_code=False, use_safetensors=True, weights_only=True)
        return base_load(cls, str(source), *args, **kwargs)

    Qwen3TTSModel.from_pretrained = classmethod(strict)
    main_export(str(source), output=raw, task="text-to-audio", library_name="qwen3_tts",
                framework="pt", device="cpu", local_files_only=True, trust_remote_code=False,
                force_download=False, convert_tokenizer=True)
    if not (raw / "tokenizer.json").is_file():
        from transformers import AutoTokenizer
        tokenizer = AutoTokenizer.from_pretrained(str(source), use_fast=True,
                                                  local_files_only=True, trust_remote_code=False)
        if not tokenizer.is_fast:
            raise ValueError("Local tokenizer cannot emit the portable JSON")
        tokenizer.backend_tokenizer.save(str(raw / "tokenizer.json"))
    out.mkdir(exist_ok=False)
    compress = {
        "openvino_talker_model": dict(mode=nncf.CompressWeightsMode.INT8_ASYM),
        "openvino_code_predictor_model": dict(mode=nncf.CompressWeightsMode.INT8_ASYM),
    }
    core = ov.Core()
    digests = {}
    for name in sorted(REQUIRED):
        src, dest = raw / name, out / name
        if Path(name).stem in compress:
            if src.suffix == ".xml":
                graph = core.read_model(str(src))
                graph = nncf.compress_weights(graph, **compress[src.stem])
                ov.save_model(graph, str(dest), compress_to_fp16=False)
        else:
            try:
                os.link(src, dest)
            except OSError:
                shutil.copyfile(src, dest)
    for name in sorted(REQUIRED):
        with (out / name).open("rb") as f:
            digests[name] = file_digest(f, "sha256").hexdigest()
    (out / "amadeus-runtime.json").write_text(json.dumps({
        "profile": "ov-cpu-pilot-int8-v1", "sha256": digests,
    }, indent=2) + "\n", encoding="utf-8")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    selection = p.add_mutually_exclusive_group(required=True)
    selection.add_argument("--checkpoint")
    selection.add_argument("--base-reference", action="store_true", help="Control: fixed reference, no updates")
    p.add_argument("--tag", default="ov-pilot")
    p.add_argument("--lr", type=float, default=1e-5)
    args = p.parse_args()
    os.environ.update(OPENVINO_TELEMETRY_DISABLED="1", TOKENIZERS_PARALLELISM="false")
    sys.path.insert(0, str(Path("build/kurisu-export-torch").resolve(strict=True)))
    torch = activate_runtime("cpu")
    if torch.__version__ != "2.11.0+cpu" or not callable(torch.jit.trace):
        raise ValueError("CPU export requires isolated Torch 2.11.0+cpu")
    import psutil
    if psutil.virtual_memory().available < 9 * 1024**3:
        raise MemoryError("Less than 9 GiB free before local CPU export")
    root = work_path(args.tag)
    root.mkdir(exist_ok=False)
    split_source = work_path("split.json").read_bytes()
    split = json.loads(split_source)
    data = Path("assets/Makise_Kurisu_Voice").resolve(strict=True)
    base = model_root()
    with (base / "model.safetensors").open("rb") as f:
        weight_digest = file_digest(f, "sha256").hexdigest()
    provenance = sha256(split_source + weight_digest.encode() + b"/codec-v2").hexdigest()
    qwen = load("cpu", torch)
    named, step = {}, 0
    if args.checkpoint:
        named = adapt(qwen, torch)
        step = restore(work_path(args.checkpoint), named, None, provenance, args.lr)
    samples, sr = wav(split["reference"], data, ref=True)
    speaker = qwen.model.extract_speaker_embedding(samples, sr)
    result = merge_export(qwen, base, root / "merged", torch, speaker, expect_adapter=bool(args.checkpoint))
    print(json.dumps({"merged_layers": result, "step": step}), flush=True)
    del qwen, named, speaker
    export(root / "raw", root / "cpu", root / "merged")
    print("Isolated CPU model exported.", flush=True)


if __name__ == "__main__":
    main()

