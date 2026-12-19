"""Dedicated CPU OpenVINO worker for the locally generated Kurisu package."""
import base64
import hashlib
import json
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
MODEL = ROOT / "build" / "kurisu-ov-cpu"
PILOT = ROOT / "build" / "kurisu-pilot" / "ov-stable" / "cpu"
DEPS = ROOT / "build" / "kurisu-runtime"
GRAPH = ("codec_decoder", "code_predictor_embeddings", "code_predictor_model",
         "talker_embeddings", "talker_model", "text_embeddings", "tokenizer", "detokenizer")
REQUIRED = frozenset(("config.json", "generation_config.json", "tokenizer_config.json", "tokenizer.json") +
                     tuple(f"openvino_{name}.{ext}" for name in GRAPH for ext in ("xml", "bin")))


def validate_model(folder, *, pilot=False):
    folder = folder.resolve(strict=True)
    marker = folder / "amadeus-runtime.json"
    if marker.stat().st_size > 16_384:
        raise ValueError("Invalid TTS manifest")
    meta = json.loads(marker.read_text("utf-8"))
    profile = "ov-cpu-pilot-int8-v1" if pilot else "ov-cpu-int4-int8-v1"
    if meta.get("profile") != profile or set(meta.get("sha256", ())) != REQUIRED:
        raise ValueError("Invalid TTS file list")
    for name, digest in meta["sha256"].items():
        f = (folder / name).resolve(strict=True)
        if f.parent != folder or f.stat().st_size > 2 * 1024**3:
            raise ValueError("Invalid TTS file")
        with f.open("rb") as reader:
            if hashlib.file_digest(reader, "sha256").hexdigest() != digest:
                raise ValueError("Invalid TTS file digest")
    config = json.loads((folder / "config.json").read_text("utf-8"))
    if config.get("tts_model_type") != "custom_voice" or config.get("auto_map"):
        raise ValueError("Invalid TTS config")
    ids = config.get("talker_config", {}).get("spk_id", {})
    accepted = set(ids) == {"pilot"} if pilot else {"kurisu", "amadeus", "phone"} <= set(ids)
    if not accepted:
        raise ValueError("Invalid voices")


def main(style):
    if style not in ("kurisu", "amadeus", "phone", "pilot"):
        raise ValueError("Unknown voice")
    os.environ.update(HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", HF_HUB_DISABLE_TELEMETRY="1",
                      OPENVINO_TELEMETRY_DISABLED="1", DO_NOT_TRACK="1")
    sys.path.insert(0, str(DEPS))
    import psutil
    if psutil.virtual_memory().available < 5 * 1024**3:
        raise MemoryError("Not enough RAM for optional voice")
    folder = PILOT if style == "pilot" else MODEL
    validate_model(folder, pilot=style == "pilot")
    import openvino_genai as genai
    import numpy as np

    p = genai.Text2SpeechPipeline(str(folder), "CPU", INFERENCE_NUM_THREADS=8, PERFORMANCE_HINT="LATENCY")
    print(json.dumps({"ready": True}), flush=True)
    for line in iter(lambda: sys.stdin.readline(4096), ""):
        try:
            row = json.loads(line)
            if set(row) != {"text"} or type(row["text"]) is not str or not 1 <= len(row["text"]) <= 90:
                raise ValueError("Invalid text part")
            text = row["text"]
            config = p.get_generation_config()
            cap = min(288, max(75, len(text) * 6 + 14))
            config.max_new_tokens = cap
            result = p.generate(text, generation_config=config, speaker=style, language="japanese")
            samples = np.asarray(result.speeches[0].data).reshape(-1)
            if (result.output_sample_rate != 24000 or not np.isfinite(samples).all()
                    or not 0 < len(samples) < min(32*24000, cap*1920-1920)
                    or np.max(np.abs(samples)) < 1e-5):
                raise ValueError("Invalid or truncated wave")
            wire = base64.b64encode(samples.astype("<f4", copy=False).tobytes()).decode("ascii")
            print(json.dumps({"rate": 24000, "pcm": wire}), flush=True)
        except Exception:
            print(json.dumps({"error": "synthesis unavailable"}), flush=True)


if __name__ == "__main__":
    main(sys.argv[1])
