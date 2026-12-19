"""Synthetic Japanese fixed-voice loopback. No audio input or playback."""
from time import perf_counter
from amadeus.speech import JapaneseVoice, Transcriber
import argparse
import re

SAMPLES = ("こんにちは。今日は何を調べますか。","面接は月曜日です。","この仮説を実験で確かめましょう。",
           "面接は2026-12-19（土）ですね。", "面接は2026-12-21（月）です。", "試験は2027-01-04（月）です。")


def normalized(text):
    text = re.sub(r"(\d{4})-0?(\d+)-0?(\d+)（(.)）", r"\1年\2月\3日\4曜日", text)
    return re.sub(r"[\s、。！？?!,.]", "", text)


def run():
    import numpy as np
    parser = argparse.ArgumentParser()
    parser.add_argument("--tts-only", action="store_true")
    parser.add_argument("--seed", type=int, default=0)
    args = parser.parse_args()
    np.random.seed(args.seed)
    start = perf_counter()
    voice = JapaneseVoice()
    print("load",round(perf_counter()-start,3),"rate",voice.rate)
    asr = None if args.tts_only else Transcriber("ja")
    mismatches = []
    for text in SAMPLES:
        start = perf_counter()
        samples = voice.generate(text)
        elapsed = perf_counter()-start
        length = len(samples)/voice.rate
        print(text, "duration",round(length,3),"synthesis",round(elapsed,3),"RTF",round(elapsed/length,3))
        if asr:
            start = perf_counter()
            decoded = asr.decode(samples,voice.rate)
            print("decoded",decoded,"elapsed",round(perf_counter()-start,3))
            if normalized(text) != normalized(decoded):
                mismatches.append(text)
    if mismatches:
        raise SystemExit(f"Review differences: {mismatches}")

if __name__=="__main__":
    run()
