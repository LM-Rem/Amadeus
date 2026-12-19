"""Bench the independent CPU TTS export, optionally using the default output device."""
import argparse
import json
import os
from pathlib import Path
import sys
from threading import Event
from time import monotonic

from amadeus.kurisu_voice_worker import validate_model
from research.voice.kurisu_pilot import PROMPTS, work_path


def device_start(signal, rate, active, start):
    import sounddevice as sd
    finished = Event()
    result = {}
    position = 0

    def block(outdata, frames, timing, status):
        nonlocal position
        outdata.fill(0)
        remaining = min(frames, len(signal) - position)
        outdata[:remaining, 0] = signal[position:position + remaining]
        if position <= active < position + remaining:
            result["device_first_signal_sec"] = round(
                monotonic() - start + max(0., timing.outputBufferDacTime - timing.currentTime)
                + (active - position) / rate, 3,
            )
        if status.output_underflow:
            result["output_underflow"] = True
        position += remaining
        if position == len(signal):
            raise sd.CallbackStop

    with sd.OutputStream(samplerate=rate, channels=1, dtype="float32",
                         callback=block, finished_callback=finished.set):
        if not finished.wait(len(signal) / rate + 4) or "device_first_signal_sec" not in result:
            raise RuntimeError("Output device did not drain or confirm the signal")
    return result


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--bundle", required=True, help="Local tag containing cpu/ package")
    p.add_argument("--tag", required=True, help="Name for the measured sample output")
    p.add_argument("--play-first", action="store_true", help="Play one short original prompt; no microphone")
    p.add_argument("--heldout", type=int, choices=range(0, 7), default=0)
    p.add_argument("--holdout-offset", type=int, choices=range(0, 7), default=0)
    args = p.parse_args()
    os.environ.update(HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1",
                      OPENVINO_TELEMETRY_DISABLED="1", DO_NOT_TRACK="1")
    sys.path.insert(0, str(Path("build/kurisu-runtime").resolve(strict=True)))
    import numpy as np
    import openvino_genai as genai
    import psutil
    import soundfile as sf
    path = work_path(f"{args.bundle}/cpu")
    start = monotonic()
    validate_model(path, pilot=True)
    model = genai.Text2SpeechPipeline(str(path), "CPU", INFERENCE_NUM_THREADS=8, PERFORMANCE_HINT="LATENCY")
    print(json.dumps({"cold_sec": round(monotonic()-start, 3)}), flush=True)
    proc = psutil.Process()
    dest = work_path(args.tag)
    dest.mkdir(exist_ok=False)
    split = json.loads(work_path("split.json").read_bytes())
    rows = split["sets"]["test"][args.holdout_offset:args.holdout_offset + args.heldout]
    for i, text in enumerate([*PROMPTS, *(r["text"] for r in rows)], start=1):
        conf = model.get_generation_config()
        conf.max_new_tokens = 95
        start = monotonic()
        out = model.generate(text, generation_config=conf, speaker="pilot", language="japanese")
        wave = np.asarray(out.speeches[0].data, dtype=np.float32).reshape(-1)
        seconds = monotonic() - start
        active = np.flatnonzero(np.abs(wave) >= .018)
        if out.output_sample_rate != 24000 or not np.isfinite(wave).all() or not len(active):
            raise ValueError("Invalid pilot CPU waveform")
        row = {"sample": i, "ready_sec": round(seconds, 3), "duration": round(len(wave)/24000, 3),
               "hit_frame_cap": len(wave) >= 94 * 1920, "leading_signal_sec": round(int(active[0])/24000, 3),
               "peak_working_mib": round(proc.memory_info().peak_wset / 1024**2)}
        if args.play_first and i == 1:
            row.update(device_start(wave, 24000, int(active[0]), start))
        print(json.dumps(row), flush=True)
        sf.write(dest / f"{i:02}.wav", wave, 24000, subtype="PCM_16")


if __name__ == "__main__":
    main()

