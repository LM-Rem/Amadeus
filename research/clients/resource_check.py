"""Read-only diagnostics for optional local packs. Never import vendor code."""
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2] / "assets"


def child(root, name):
    path = (root / name).resolve()
    if not path.is_relative_to(root.resolve()) or not path.is_file():
        raise ValueError("文件缺失或超出资源目录")
    return path


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def digest(path):
    result = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            result.update(chunk)
    return result.hexdigest()


def inspect_model(root):
    pack = root / "live2d/kurisu"
    source = root / "Amadeus2026_assets/live2d/kurisu"
    name = "amadeusV1.model3.json"
    model = read(child(pack, name))
    refs = model["FileReferences"]
    names = [name, refs["Moc"], refs["Physics"], refs["DisplayInfo"], *refs["Textures"]]
    names.extend(m["File"] for group in refs["Motions"].values() for m in group)
    for file in names:
        path = child(pack, file)
        if not path.stat().st_size or digest(path) != digest(child(source, file)):
            raise ValueError("引用文件为空或与来源不一致")
        if file.endswith(".json"):
            read(path)
    moc = child(pack, refs["Moc"]).read_bytes()
    if not moc.startswith(b"MOC3"):
        raise ValueError("模型头无效")
    params = {p["Id"] for p in read(child(pack, refs["DisplayInfo"]))["Parameters"]}
    declared = {key for group in model["Groups"] for key in group["Ids"]}
    missing = sorted(k for k in declared - params if k.encode() not in moc)
    return f"{len(names)} 个引用及清单与来源一致，显示信息和二进制均未找到 {missing}"


def tensor_count(path):
    with path.open("rb") as stream:
        size = int.from_bytes(stream.read(8), "little")
        if not 2 <= size <= 32 * 1024 * 1024:
            raise ValueError("权重文件头长度异常")
        header = json.loads(stream.read(size))
    spans = sorted(v["data_offsets"] for k, v in header.items() if k != "__metadata__")
    cursor = 0
    for start, end in spans:
        if start != cursor or end < start:
            raise ValueError("张量区间异常")
        cursor = end
    if not spans or cursor + size + 8 != path.stat().st_size:
        raise ValueError("权重长度不符")
    return len(spans)


def inspect_voice(root):
    pack = root / "Makise_Kurisu_Qwen3_TTS"
    config = read(child(pack, "config.json"))
    ids = config["talker_config"]["spk_id"]
    counts = [tensor_count(child(pack, prefix + "model.safetensors"))
              for prefix in ("", "speech_tokenizer/")]
    return f"{config['tts_model_type']} · {config['tts_model_size']} · {len(ids)} 个音色，主模型和语音分词器张量数 {counts}"


def inspect_dataset(root):
    pack = root / "Makise_Kurisu_Voice"
    seen, counts = set(), {}
    for split in ("train", "validation", "test"):
        labels = child(pack, f"labels/kurisu_tts_v3/{split}.jsonl")
        count = 0
        with labels.open(encoding="utf-8-sig") as stream:
            for line in stream:
                row = json.loads(line)
                audio = child(pack / "data" / split, row["file_name"])
                if audio in seen or digest(audio) != row["sha256"]:
                    raise ValueError(f"{split} 第 {count + 1} 条路径重复或摘要不符")
                seen.add(audio)
                count += 1
        if not count:
            raise ValueError("空标注集")
        counts[split] = count
    return f"按三份标注逐条验证音频摘要通过 {counts}"


if __name__ == "__main__":
    failed = False
    for label, check in (("Live2D", inspect_model), ("TTS", inspect_voice), ("语料", inspect_dataset)):
        try:
            print(label, check(ROOT))
        except (OSError, ValueError, KeyError, TypeError) as exc:
            failed = True
            print(label, "检查失败", str(exc) if type(exc) is ValueError else type(exc).__name__)
    raise SystemExit(int(failed))
