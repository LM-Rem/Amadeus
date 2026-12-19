"""Local-only Japanese Qwen3-TTS 0.6B voice pilot (never edits the Base)."""
import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import random
import sys
import time

from research.voice.kurisu_pilot_data import lexical, safe_audio, verify_wav

WORK = Path("build/kurisu-pilot").resolve()
PROMPTS = (
    "分析は終わった。今から結果を確認するわ。",
    "遅くなったね。続きは明日でいいよ。",
    "数字だけじゃ判断できない。もう一度測って。",
)
MODEL_FILES = ("config.json", "generation_config.json", "model.safetensors", "merges.txt",
               "preprocessor_config.json", "tokenizer_config.json", "vocab.json",
               "speech_tokenizer/config.json", "speech_tokenizer/model.safetensors",
               "speech_tokenizer/preprocessor_config.json")


def work_path(name):
    path = (WORK / name).resolve()
    if path == WORK or not path.is_relative_to(WORK):
        raise ValueError("All pilot outputs must stay in build/kurisu-pilot")
    return path


def activate_runtime(device):
    if device == "cuda:0":
        extra = Path("build/kurisu-pilot-cuda").resolve()
        if not (extra / "torch").is_dir():
            raise RuntimeError("Install isolated CUDA Torch before requesting GPU")
        sys.path.insert(0, str(extra))
    for path in ("build/kurisu-runtime", "build/kurisu-pilot-deps"):
        sys.path.insert(0, str(Path(path).resolve(strict=True)))
    for key in ("HF_HUB_OFFLINE", "TRANSFORMERS_OFFLINE", "HF_DATASETS_OFFLINE",
                "HF_HUB_DISABLE_TELEMETRY", "DO_NOT_TRACK"):
        os.environ[key] = "1"
    import torch
    torch.set_num_threads(4)
    if device == "cuda:0" and not torch.cuda.is_available():
        raise RuntimeError("CUDA not available in the isolated environment")
    return torch


def model_root():
    root = Path("models/Qwen3-TTS-0.6B").resolve(strict=True)
    for name in MODEL_FILES:
        path = (root / name).resolve(strict=True)
        if not path.is_relative_to(root) or not path.is_file():
            raise ValueError("Unexpected checkpoint file location")
        if path.suffix == ".json" and "auto_map" in json.loads(path.read_text(encoding="utf-8")):
            raise ValueError("Remote model definitions are refused")
    cfg = json.loads((root / "config.json").read_text(encoding="utf-8"))
    if (cfg["tts_model_type"], cfg["tts_model_size"], cfg["tokenizer_type"]) != (
        "base", "0b6", "qwen3_tts_tokenizer_12hz"
    ):
        raise ValueError("Qwen3-TTS 0.6B 12Hz Base required")
    return root


def load(device, torch):
    from qwen_tts import Qwen3TTSModel
    dtype = torch.bfloat16 if device == "cuda:0" else torch.float32
    return Qwen3TTSModel.from_pretrained(
        str(model_root()), device_map=device, dtype=dtype, attn_implementation="sdpa",
        trust_remote_code=False, local_files_only=True, use_safetensors=True,
    )


def wav(row, data, ref=False):
    import soundfile as sf
    path = safe_audio(data / row["file" if ref else "audio"], data)
    verify_wav(path, row["sha256"], row["duration_seconds" if ref else "duration"])
    return sf.read(path, dtype="float32")


def adapt(qwen, torch):
    from peft import LoraConfig, inject_adapter_in_model
    qwen.model.requires_grad_(False)
    decoder = qwen.model.talker.model
    inject_adapter_in_model(LoraConfig(r=8, lora_alpha=16, target_modules=["q_proj", "v_proj"]), decoder)
    named = {name: p for name, p in decoder.named_parameters() if p.requires_grad}
    if not named or any("lora_" not in key for key in named):
        raise ValueError("Non-adapter trainable parameters")
    for param in named.values():
        param.data = param.data.float()
    return named


def snapshot(path, named, optim, torch, step, provenance, devices, loss):
    from safetensors.torch import save_file
    path.mkdir()
    tensors = {f"param.{k}": p.detach().cpu().contiguous() for k, p in named.items()}
    for key, param in named.items():
        for state, value in optim.state[param].items():
            tensors[f"optim.{state}.{key}"] = value.detach().cpu().contiguous()
    save_file(tensors, str(path / "state.safetensors"))
    (path / "state.json").write_text(json.dumps({
        "step": step, "provenance": provenance, "last_loss": loss, "devices": devices,
        "adapter": "peft-talkermodel-qv-r8-a16-codec-v2", "optimizer": "AdamW-fp32", "lr": optim.param_groups[0]["lr"],
    }, indent=2) + "\n", encoding="utf-8")


def restore(path, named, optim, provenance, rate):
    from safetensors.torch import load_file
    import torch
    state = json.loads((path / "state.json").read_text(encoding="utf-8"))
    if state["provenance"] != provenance or state["lr"] != rate:
        raise ValueError("Original dataset split, Base weights and learning rate must match on resume")
    values = load_file(str(path / "state.safetensors"))
    with torch.no_grad():
        for key, param in named.items():
            weight = values[f"param.{key}"]
            if weight.shape != param.shape:
                raise ValueError("Adapter structure differs")
            param.copy_(weight.to(param.device))
            if optim is not None:
                optim.state[param] = {name: values[f"optim.{name}.{key}"].to(
                    "cpu" if name == "step" else param.device)
                    for name in ("step", "exp_avg", "exp_avg_sq")
                }
    return int(state["step"])


def teacher_forcing(qwen, text, codes, speaker, torch):
    # Derive the non-streaming Japanese prefix from Qwen's installed generation
    # path. Project the 0.6B text dimensions before adding codec embeddings.
    talker = qwen.model.talker
    cfg, tc = qwen.model.config, talker.config
    device = talker.device
    tok = qwen.processor(text=qwen._build_assistant_text(text), return_tensors="pt")["input_ids"].to(device)
    vocab = talker.get_input_embeddings()

    def ids(xs):
        return torch.tensor([xs], device=device, dtype=torch.long)

    def te(xs):
        return talker.text_projection(talker.get_text_embeddings()(xs))

    t_bos, t_eos, t_pad = te(ids([cfg.tts_bos_token_id, cfg.tts_eos_token_id, cfg.tts_pad_token_id])).chunk(3, 1)
    control = vocab(ids([tc.codec_think_id, tc.codec_think_bos_id,
                         tc.codec_language_id["japanese"], tc.codec_think_eos_id]))
    prefix = torch.cat((te(tok[:, :3]), torch.cat(
        (t_pad.expand(-1, 5, -1), t_bos), 1) + torch.cat((
            control, speaker.view(1, 1, -1).to(talker.dtype), vocab(ids([tc.codec_pad_id]))), 1)), 1)
    content = torch.cat((te(tok[:, 3:-5]), t_eos), 1) + vocab(ids([tc.codec_pad_id]))
    bos = t_pad + vocab(ids([tc.codec_bos_id]))
    audio = vocab(codes[:, 0]).unsqueeze(0)
    for index, emb in enumerate(talker.code_predictor.get_input_embeddings()):
        audio = audio + emb(codes[:, index + 1]).unsqueeze(0)
    inputs = torch.cat((prefix, content, bos, audio + t_pad), 1)
    start = inputs.shape[1] - len(codes) - 1
    attention = torch.ones(inputs.shape[:2], device=device, dtype=torch.long)
    output = talker(inputs_embeds=inputs, attention_mask=attention,
                    use_cache=False, output_hidden_states=True)
    target = torch.cat((codes[:, 0], ids([tc.codec_eos_token_id]).flatten()))
    logits = output.logits[0, start:start + len(target)].float()
    frame_loss = torch.nn.functional.cross_entropy(logits, target, reduction="none")
    # EOS is one frame in otherwise short dialogues: modest weight prevents a
    # frame-average objective from overlooking pauses and stopping behaviour.
    main = (frame_loss[:-1].sum() + 3.0 * frame_loss[-1]) / (len(codes) + 3.0)
    hidden = output.hidden_states[0][-1][0, start:start + len(codes)]
    subtokens, _ = talker.forward_sub_talker_finetune(codes, hidden)
    # Codebook-specific heads are already aligned with residual codes 1..15;
    # applying the default causal shift here instead would target the next head.
    residual = torch.nn.functional.cross_entropy(
        subtokens.float().reshape(-1, subtokens.shape[-1]), codes[:, 1:].reshape(-1))
    return main + .15 * residual


def cached_codes(qwen, rows, data, torch):
    codec = qwen.model.speech_tokenizer
    codes = []
    with torch.no_grad():
        for i in range(0, len(rows), 8):
            batch = [wav(row, data)[0] for row in rows[i:i + 8]]
            encoded = codec.encode(batch, sr=24000).audio_codes
            codes.extend(token.detach().cpu().long() for token in encoded)
    for token in codes:
        if not (token.ndim == 2 and 6 <= len(token) <= 64 and token.shape[1] == 16):
            raise ValueError("Unexpected codec shape or duration")
    return codes


def training(qwen, args, split, data, torch, provenance):
    if args.device != "cuda:0":
        raise ValueError("This bounded training experiment requires CUDA")
    if torch.cuda.mem_get_info()[0] < 6 * 1024**3:
        raise RuntimeError("Less than 6 GiB free before training, leaving other apps alone")
    launch = time.monotonic()
    speaker_wav, rate = wav(split["reference"], data, ref=True)
    speaker = qwen.model.extract_speaker_embedding(speaker_wav, rate).clone().detach()
    rows = split["sets"]["train"]
    codes = cached_codes(qwen, rows, data, torch)
    named = adapt(qwen, torch)
    opt = torch.optim.AdamW(list(named.values()), lr=args.lr, foreach=False)
    location = work_path(args.tag)
    location.mkdir(exist_ok=False)
    first = restore(work_path(args.resume), named, opt, provenance, args.lr) if args.resume else 0
    if first >= args.steps:
        raise ValueError("The target step must exceed the loaded step")
    before = {key: p.detach().clone() for key, p in named.items() if "lora_B" in key}
    print(json.dumps({"prepared_sec": round(time.monotonic()-launch, 2), "rows": len(rows),
                      "trainable": sum(p.numel() for p in named.values()), "resume_step": first}), flush=True)
    qwen.model.eval()  # no LoRA dropout; disable all other training-time randomness.
    losses = []
    start = time.monotonic()
    order = list(range(len(rows)))
    random.Random(split["seed"]).shuffle(order)
    for s in range(first, args.steps):
        opt.zero_grad(set_to_none=True)
        n = order[s % len(order)]
        loss = teacher_forcing(qwen, rows[n]["text"], codes[n].to(args.device), speaker, torch)
        value = float(loss.detach())
        if not math.isfinite(value):
            raise RuntimeError("Non-finite training loss")
        loss.backward()
        norm = float(torch.nn.utils.clip_grad_norm_(list(named.values()), 1.0, error_if_nonfinite=True))
        if norm <= 0:
            raise RuntimeError("No nonzero adapter gradient")
        opt.step()
        losses.append(value)
        if s == first or (s + 1) % 16 == 0 or s + 1 == args.steps:
            print(json.dumps({"step": s+1, "loss": round(value, 5), "grad": round(norm, 5),
                              "peak_reserved_mib": round(torch.cuda.max_memory_reserved()/1024**2),
                              "peak_allocated_mib": round(torch.cuda.max_memory_allocated()/1024**2),
                              "train_sec": round(time.monotonic()-start, 2)}), flush=True)
        if (s + 1) % args.save_every == 0 or s + 1 == args.steps:
            snapshot(location / f"step-{s+1:04d}", named, opt, torch, s+1, provenance,
                     {"name": torch.cuda.get_device_name(), "torch": torch.__version__}, value)
    if not any(not torch.equal(before[key], named[key]) for key in before):
        raise RuntimeError("Adapter parameters did not update")
    print(json.dumps({"updated": True, "mean_train_loss": sum(losses)/len(losses)}), flush=True)


def audition(qwen, args, split, data, torch, provenance):
    import numpy as np
    import soundfile as sf
    if args.resume:
        named = adapt(qwen, torch)
        step = restore(work_path(args.resume), named, None, provenance, args.lr)
    else:
        step = 0
    qwen.model.eval()
    out = work_path(args.tag)
    out.mkdir(exist_ok=False)
    start = time.monotonic()
    ref = split["reference"]
    audio, rate = wav(ref, data, ref=True)
    if args.icl:
        prompt = qwen.create_voice_clone_prompt(ref_audio=(audio, rate), ref_text=ref["text"])
    else:
        spk = qwen.model.extract_speaker_embedding(audio, rate)
        prompt = {"ref_code": [None], "ref_spk_embedding": [spk], "x_vector_only_mode": [True], "icl_mode": [False]}
    print(json.dumps({"ref_sec": round(time.monotonic()-start, 2), "step": step}), flush=True)
    forbidden = {row["key"] for name, rows in split["sets"].items() for row in rows}
    heldout = split["sets"][args.eval_split][args.holdout_offset:args.holdout_offset + args.heldout]
    for i, text in enumerate([*PROMPTS, *(row["text"] for row in heldout)]):
        if i < len(PROMPTS) and lexical(text) in forbidden:
            raise ValueError("Audition text matches corpus selection")
        torch.manual_seed(100 + i)
        start = time.monotonic()
        audio, sr = qwen.generate_voice_clone(text=text, language="Japanese", voice_clone_prompt=prompt,
                                              non_streaming_mode=True, max_new_tokens=95)
        raw = np.asarray(audio[0], dtype=np.float32)
        if sr != 24000 or raw.ndim != 1 or not np.all(np.isfinite(raw)) or not 0.2 < len(raw)/sr <= 8:
            raise ValueError("Malformed output from 0.6B")
        active = np.flatnonzero(np.abs(raw) >= .018)
        if not len(active):
            raise ValueError("0.6B produced silence")
        print(json.dumps({"sample": i+1, "ready_sec": round(time.monotonic()-start, 3),
                          "duration": round(len(raw)/sr, 3), "hit_frame_cap": len(raw) >= 94 * 1920,
                          "leading_signal_sec": round(int(active[0])/sr, 3),
                          "peak_allocated_mib": round(torch.cuda.max_memory_allocated()/1024**2)
                          if args.device == "cuda:0" else None}), flush=True)
        sf.write(out / f"{i+1:02}.wav", raw, sr, subtype="PCM_16")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("command", choices=["audition", "train"])
    p.add_argument("--device", choices=["cuda:0", "cpu"], default="cuda:0")
    p.add_argument("--tag", required=True)
    p.add_argument("--resume")
    p.add_argument("--steps", type=int, default=96)
    p.add_argument("--save-every", type=int, default=48)
    p.add_argument("--lr", type=float, default=1e-5)
    p.add_argument("--icl", action="store_true", help="Untrained reference using audio and its text")
    p.add_argument("--heldout", type=int, choices=range(0, 7), default=0)
    p.add_argument("--holdout-offset", type=int, choices=range(0, 7), default=0)
    p.add_argument("--eval-split", choices=["validation", "test"], default="test")
    args = p.parse_args()
    if not 1 <= args.steps <= 384 or not 1 <= args.save_every <= 384 or not 0 < args.lr <= .001:
        p.error("Pilot is limited to 384 local updates")
    if args.icl and args.resume:
        p.error("Do not mix adapter evaluation with a differently conditioned reference")
    path = work_path("split.json")
    source = path.read_bytes()
    split = json.loads(source)
    data = Path("assets/Makise_Kurisu_Voice").resolve(strict=True)
    base = model_root()
    with (base / "model.safetensors").open("rb") as fh:
        weight_digest = hashlib.file_digest(fh, "sha256").hexdigest()
    provenance = hashlib.sha256(source + weight_digest.encode() + b"/codec-v2").hexdigest()
    torch = activate_runtime(args.device)
    torch.manual_seed(split["seed"])
    launch = time.monotonic()
    if args.command == "train" and (args.device != "cuda:0" or torch.cuda.mem_get_info()[0] < 8 * 1024**3):
        raise RuntimeError("Need at least 8 GiB free before loading 0.6B for training; no other app stopped")
    if args.device == "cuda:0":
        torch.cuda.reset_peak_memory_stats()
    qwen = load(args.device, torch)
    print(json.dumps({"load_sec": round(time.monotonic()-launch, 2), "device": args.device}), flush=True)
    (training if args.command == "train" else audition)(qwen, args, split, data, torch, provenance)


if __name__ == "__main__":
    main()

