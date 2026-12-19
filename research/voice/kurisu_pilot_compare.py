"""Evaluate the 0.6B pilot locally and render a blinded three-voice audition."""
import argparse
from html import escape
import json
from pathlib import Path
import random
import sys
from time import monotonic

from research.voice.kurisu_pilot import PROMPTS, work_path
from research.voice.kurisu_pilot_data import lexical


def distance(a, b):
    prev = list(range(len(b) + 1))
    for i, x in enumerate(a, start=1):
        row = [i]
        for j, y in enumerate(b, start=1):
            row.append(min(prev[j] + 1, row[-1] + 1, prev[j - 1] + (x != y)))
        prev = row
    return prev[-1]


def comparison():
    from amadeus.kurisu_tts import LocalKurisu
    from amadeus.speech import JapaneseVoice
    import numpy as np
    import soundfile as sf
    from threading import Event
    out = work_path("compare")
    out.mkdir(exist_ok=False)
    voices = {"f1": JapaneseVoice(), "fan17": LocalKurisu("kurisu")}
    try:
        for name, voice in voices.items():
            ready = monotonic()
            if name == "fan17":
                voice.warm(Event())
            print(json.dumps({"variant": name, "warm_sec": round(monotonic() - ready, 2)}), flush=True)
            for i, text in enumerate(PROMPTS, start=1):
                np.random.seed(99 + i)
                start = monotonic()
                audio = voice.generate(text, Event()) if name == "fan17" else voice.generate(text)
                audio = np.asarray(audio).reshape(-1)
                active = np.flatnonzero(np.abs(audio) >= .018)
                if not len(active):
                    raise RuntimeError("Comparison output has no measurable speech audio")
                print(json.dumps({"variant": name, "sample": i, "ready_sec": round(monotonic()-start, 3),
                                  "duration": round(len(audio)/voice.rate, 3),
                                  "leading_signal_sec": round(int(active[0])/voice.rate, 3)}), flush=True)
                sf.write(out / f"{name}-{i:02}.wav", audio, voice.rate, subtype="PCM_16")
    finally:
        voices["fan17"].close()


def voice_scores(tags, heldout, offset, eval_split):
    from amadeus.speech import Transcriber
    import soundfile as sf
    asr = Transcriber("ja")
    split = json.loads(work_path("split.json").read_bytes())
    texts = [*PROMPTS, *(row["text"] for row in split["sets"][eval_split][offset:offset + heldout])]
    for tag in tags:
        fixed = tag in {"fan17", "f1"}
        edits = []
        totals = []
        for i, text in enumerate(texts[:3] if fixed else texts, start=1):
            path = work_path(f"compare/{tag}-{i:02}.wav" if fixed else f"{tag}/{i:02}.wav")
            samples, sr = sf.read(path, dtype="float32")
            heard = lexical(asr.decode(samples, sr))
            want = lexical(text)
            edits.append(distance(want, heard))
            totals.append(len(want))
        print(json.dumps({"variant": tag, "synthetic": f"{sum(edits[:3])}/{sum(totals[:3])}",
                          "heldout": f"{sum(edits[3:])}/{sum(totals[3:])}" if len(edits) > 3 else None,
                          "edits_by_sample": edits}), flush=True)


def audition_html(pilot, baseline):
    directory = work_path("listen")
    directory.mkdir(exist_ok=True)
    sources = (("0.6B pilot", pilot), ("0.6B Base", baseline), ("1.7B 本地 CPU", "fan17"), ("F1", "f1"))
    perm = random.Random(62)
    blocks, answers = [], []
    for n, prompt in enumerate(PROMPTS, start=1):
        variants = list(sources)
        perm.shuffle(variants)
        players = []
        for i, (name, folder) in enumerate(variants):
            file = (work_path(f"compare/{folder}-{n:02}.wav") if folder in {"fan17", "f1"}
                    else work_path(f"{folder}/{n:02}.wav"))
            if not file.is_file():
                raise ValueError(f"试听样本 {n:02} 未准备好")
            source = "../" + file.relative_to(directory.parent).as_posix()
            letter = "ABCD"[i]
            players.append(f'<li><label>{letter} <audio controls preload="none" src="{escape(source, quote=True)}"></audio></label></li>')
        blocks.append(f'<section><h2>{n:02}.</h2><p lang="ja">{escape(prompt)}</p><ul>{"".join(players)}</ul></section>')
        answers.append(f'<p>{n:02} · ' + ' / '.join(f'{letter} {escape(name)}' for letter, (name, _) in zip("ABCD", variants)) + '</p>')
    html = """<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width"><meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; media-src 'self' file:">
<title>Amadeus 日语音色盲听</title><style>body{font:16px system-ui,sans-serif;max-width:45em;margin:2em auto;padding:0 1em;background:#f7f5fa;color:#1d1822}section,details{background:white;margin:1em 0;padding:1em 1.5em;border-radius:12px}h2{margin:0}ul{padding:0;list-style:none}li{margin:.5em 0}audio{vertical-align:middle;width:min(17em,78vw);margin-left:.8em}</style>
<h1>Amadeus 日语音色盲听</h1><p>每组是同一句日语，A–D 顺序每组不同。先记下哪个更自然、哪个更像你想要的音色，再展开答案。只试听本机预先合成的样本，不是实时录音或网络服务。各引擎保留默认响度，音量不是音色质量。</p>
""" + "".join(blocks) + '<details><summary>听完后揭晓</summary>' + "".join(answers) + "</details></html>"
    (directory / "index.html").write_text(html, encoding="utf-8")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("command", choices=["compare", "scores", "page"])
    p.add_argument("--baseline", default="base-gpu")
    p.add_argument("--pilot", default="tuned-gpu")
    p.add_argument("--heldout", type=int, choices=range(0, 7), default=2)
    p.add_argument("--holdout-offset", type=int, choices=range(0, 7), default=0)
    p.add_argument("--eval-split", choices=["test", "validation"], default="test")
    args = p.parse_args()
    if args.command == "compare":
        comparison()
    elif args.command == "scores":
        voice_scores([args.baseline, args.pilot, "fan17", "f1"], args.heldout, args.holdout_offset, args.eval_split)
    else:
        audition_html(args.pilot, args.baseline)


if __name__ == "__main__":
    main()

