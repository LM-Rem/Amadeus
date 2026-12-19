"""Deterministic, scene-disjoint local dialogue split for the Kurisu pilot."""
import argparse
import hashlib
import json
import random
import re
from collections import Counter
from pathlib import Path
import unicodedata
import wave


SPLITS = ("train", "validation", "test")


def lexical(text):
    return "".join(c for c in unicodedata.normalize("NFKC", text).casefold()
                   if unicodedata.category(c)[0] in ("L", "N", "M"))


def clean(row, label):
    text = (label.get("v3_text") or "").strip()
    duration = float(row.get("duration_seconds") or 0)
    cer = [label.get(c) for c in ("asr_cer_qwen3", "asr_cer_anime_whisper")]
    return (
        row.get("language") == "ja"
        and row.get("character_variant") == label.get("v3_voice") == "kurisu"
        and row.get("medium") == "game" and row.get("style") == "speech"
        and row.get("transcript_source") in {"manual_review", "game_script_bytecode"}
        and row.get("quality_tier") == "A" and label.get("v3_kept") is True
        and row.get("contamination_score") == 0 and row.get("clipped_samples") == 0
        and float(row.get("snr_est_db") or 0) >= 30
        and 0.95 <= duration <= 4.3 and 5 <= len(lexical(text)) <= 40
        and re.search("[\u3041-\u30ff]", text) and "[" not in text and "]" not in text
        and not label.get("v3_tags") and not label.get("v3_tag_only")
        and all(isinstance(v, (float, int)) and 0 <= v <= .08 for v in cer)
        and bool(row.get("scene")) and bool(row.get("source_group")) and bool(row.get("sha256"))
    )


def scene(row):
    return row["source_group"], row["scene"]


def choose_disjoint(candidates, reference_scene, reference_text, reference_checksum):
    """Hold published test/validation first; exclude leaks even if upstream changes."""
    seen_scenes = {reference_scene}
    seen_text, seen_audio = {lexical(reference_text)}, {reference_checksum}
    output = {}
    for name in reversed(SPLITS):
        rows = []
        for row in candidates[name]:
            if scene(row) in seen_scenes or row["key"] in seen_text or row["sha256"] in seen_audio:
                continue
            seen_text.add(row["key"])
            seen_audio.add(row["sha256"])
            rows.append(row)
        output[name] = rows
        seen_scenes.update(scene(row) for row in rows)
    return output


def jsonlines(path):
    with path.open(encoding="utf-8") as fh:
        return [json.loads(line) for line in fh if line.strip()]


def safe_audio(path, root):
    path = path.resolve(strict=True)
    if not path.is_relative_to(root) or path.suffix.lower() != ".wav":
        raise ValueError("Audio outside local dataset")
    return path


def verify_wav(path, digest, duration):
    if path.stat().st_size >= 700_000 or hashlib.sha256(path.read_bytes()).hexdigest() != digest:
        raise ValueError("Local WAV checksum or storage changed")
    with wave.open(str(path), "rb") as fh:
        frames = fh.getnframes()
        if (fh.getnchannels(), fh.getsampwidth(), fh.getframerate()) != (1, 2, 24000):
            raise ValueError("Unexpected local WAV format")
        if abs(frames / 24000 - duration) > .020 or len(fh.readframes(frames)) != 2 * frames:
            raise ValueError("Local WAV length does not match metadata")


def create(root, count, seed=42):
    root = root.resolve(strict=True)
    ref = json.loads((root / "reference/reference.json").read_text(encoding="utf-8"))["ja"]
    if ref["file"] != "reference/ja.wav" or ref["language"] != "ja":
        raise ValueError("Not the designated Japanese reference")
    verify_wav(safe_audio(root / ref["file"], root), ref["sha256"], ref["duration_seconds"])
    ref_scene = None
    raw, candidates = {}, {}
    for name in SPLITS:
        source = root / "data" / name
        rows = jsonlines(source / "metadata.jsonl")
        raw[name] = len(rows)
        labels = {r["sha256"]: r for r in jsonlines(root / "labels/kurisu_tts_v3" / (name + ".jsonl"))}
        candidates[name] = []
        for row in rows:
            if Path(row["file_name"]).stem == ref["clip_id"]:
                ref_scene = scene(row)
            label = labels.get(row.get("sha256"), {})
            if clean(row, label):
                text = label["v3_text"].strip()
                candidates[name].append({
                    "audio": (Path("data") / name / row["file_name"]).as_posix(),
                    "text": text, "key": lexical(text), "duration": row["duration_seconds"],
                    "source_group": row["source_group"], "scene": row["scene"], "sha256": row["sha256"],
                })
    if ref_scene is None:
        raise ValueError("Reference scene provenance not found")
    distinct = choose_disjoint(candidates, ref_scene, ref["text"], ref["sha256"])
    material = {}
    for name in SPLITS:
        rows = list(distinct[name])
        random.Random(seed + SPLITS.index(name)).shuffle(rows)
        limit = count if name == "train" else 12
        if len(rows) < limit:
            raise ValueError(f"Not enough eligible examples for {name}")
        # Spread the early pilot across scenes instead of sequentially fitting one take.
        rows.sort(key=lambda row: float(row["duration"]) > 3.2)
        material[name] = rows[:limit]
        for row in material[name]:
            verify_wav(safe_audio(root / row["audio"], root), row["sha256"], row["duration"])
    stats = {
        "raw": raw, "filtered": {k: len(v) for k, v in candidates.items()},
        "disjoint": {k: len(v) for k, v in distinct.items()},
        "selected": {k: {"clips": len(v), "seconds": round(sum(r["duration"] for r in v), 2),
                         "scenes": len(Counter(scene(r) for r in v))} for k, v in material.items()},
        "reference_seconds": ref["duration_seconds"],
    }
    return {"reference": ref, "sets": material, "stats": stats, "seed": seed}


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--data", type=Path, default=Path("assets/Makise_Kurisu_Voice"))
    ap.add_argument("--out", type=Path, default=Path("build/kurisu-pilot/split.json"))
    ap.add_argument("--train-count", type=int, default=96, choices=range(24, 385))
    args = ap.parse_args()
    root = Path("build/kurisu-pilot").resolve()
    if not args.out.resolve().is_relative_to(root):
        ap.error("Split containing source utterances must remain in build/kurisu-pilot.")
    result = create(args.data, args.train_count)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("x", encoding="utf-8") as fh:
        json.dump(result, fh, ensure_ascii=False)
    print(json.dumps(result["stats"], ensure_ascii=False))


if __name__ == "__main__":
    main()

