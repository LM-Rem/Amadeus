"""Opt-in Windows playback benchmark; synthetic input, real local models/output.

Run via the repository venv with --play-synthetic. Does not open the mic,
record loopback, change volume, or read the user's conversation database.
"""
import argparse
import base64
from contextlib import closing
import json
import http.client
import math
import os
from pathlib import Path
from queue import Empty, Queue
import re
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Thread
from time import perf_counter as now, sleep, time
from unittest.mock import patch
import tkinter as tk

import numpy as np

from amadeus import desktop
from amadeus.avatar import command
from amadeus.capture import BLOCK, HoldRecorder, RATE
from amadeus.local import GEMMA
from amadeus.persona import pair
from amadeus.speech import JapaneseVoice
from amadeus.voice_fast import closed_first_japanese
from amadeus.ollama_service import available
from research.voice.roundtrip import normalized

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = (("ja", "雨が止んだあとに、水たまりが残るのはどうして？", ("水たまり",)),
            ("ja", "鉛筆で字が書けるのはなぜですか？", ("鉛筆",)),
            ("ja", "海の水はどうしてしょっぱいの？", ("海",)))
# Ensure a nontrivial answer during the stop trial; only an explicit UI click sends it.
INTERRUPT = "用两句话解释，不要提我之前的问题。"


def resample(pcm, rate):
    pcm = np.asarray(pcm, dtype="float32").reshape(-1)
    resampled = np.interp(np.arange(0, len(pcm), rate / RATE), np.arange(len(pcm)), pcm)
    return np.clip(resampled * 32767, -32768, 32767).astype("<i2").tobytes()


def mandarin_fixture():
    """One original question, using a local installed zh-CN system voice only."""
    import soundfile
    # WinRT uses a bounded temporary file; no speaker output.
    with TemporaryDirectory(prefix="amadeus-mandarin-") as tmp:
        target = Path(tmp) / "phrase.wav"
        script = r"""
$ErrorActionPreference='Stop'
Add-Type -AssemblyName System.Runtime.WindowsRuntime
[Windows.Media.SpeechSynthesis.SpeechSynthesizer,Windows.Media.SpeechSynthesis,ContentType=WindowsRuntime] | Out-Null
[Windows.Media.SpeechSynthesis.SpeechSynthesisStream,Windows.Media.SpeechSynthesis,ContentType=WindowsRuntime] | Out-Null
$s=[Windows.Media.SpeechSynthesis.SpeechSynthesizer]::new()
try {
  $s.Voice=[Windows.Media.SpeechSynthesis.SpeechSynthesizer]::AllVoices |
    Where-Object {$_.Language -eq 'zh-CN'} | Select-Object -First 1
  $m=[System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.IsGenericMethodDefinition -and
    $_.GetParameters().Length -eq 1 -and $_.GetGenericArguments().Length -eq 1
  } | Select-Object -First 1
  $task=$m.MakeGenericMethod([Windows.Media.SpeechSynthesis.SpeechSynthesisStream]).Invoke(
    $null,@($s.SynthesizeTextToStreamAsync('为什么白纸在阳光下看着更亮？')))
  $task.Wait()
  $in=[System.IO.WindowsRuntimeStreamExtensions]::AsStreamForRead($task.Result)
  try {
    $stream=[IO.File]::Create($env:AMADEUS_SYNTH_FIXTURE)
    try {$in.CopyTo($stream)} finally {$stream.Dispose()}
  } finally {$in.Dispose()}
} finally {$s.Dispose()}
"""
        encoded = base64.b64encode(script.encode("utf-16-le")).decode("ascii")
        subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-EncodedCommand", encoded],
                       env={**os.environ, "AMADEUS_SYNTH_FIXTURE":str(target)},
                       check=True, timeout=20, capture_output=True,
                       creationflags=subprocess.CREATE_NO_WINDOW)
        with soundfile.SoundFile(target) as wave:
            rate = wave.samplerate
            pcm = wave.read(dtype="float32", always_2d=True).mean(axis=1)
            assert len(pcm) < rate * 10
    return resample(pcm, rate), ("白纸", "阳光"), "zh"


def fixtures():
    voice = JapaneseVoice()
    for language, text, keys in FIXTURES:
        np.random.seed(41)
        pcm, _ = voice.engine.synthesize(text, voice_style=voice.style, lang=language,
                                         total_steps=5, speed=1.05)
        yield resample(pcm, voice.rate), keys, language


class SyntheticInput:
    def __init__(self, callback, pcm):
        self.callback, self.pcm = callback, pcm

    def start(self):
        for offset in range(0, len(self.pcm), 2 * BLOCK):
            chunk = self.pcm[offset:offset + 2 * BLOCK]
            self.callback(chunk, len(chunk) // 2, None, False)

    def abort(self):
        pass

    def close(self):
        pass


class DeviceProbe:
    """Observe callbacks on the very same PortAudio stream the app opens."""
    def __init__(self, device):
        self.device = device
        self.active = None
        self.CallbackAbort = device.CallbackAbort
        self.CallbackStop = device.CallbackStop
        self.PortAudioError = device.PortAudioError


    def __getattr__(self, name):
        return getattr(self.device, name)

    def OutputStream(self, **options):
        trial, size = self.active, options["samplerate"]
        if trial is None:
            raise AssertionError("unexpected audio outside a test turn")
        fill, finish = options["callback"], options["finished_callback"]

        def measure(out, frames, timing, status):
            clock = now()
            trial.setdefault("first_callback", clock)
            offset = timing.outputBufferDacTime - timing.currentTime
            try:
                fill(out, frames, timing, status)
            finally:
                if status:
                    trial["device_flags"].append(str(status))
                if math.isfinite(offset) and 0 <= offset < 2:
                    # Reject leading silence and isolated spikes. This is an
                    # energy proxy on the already generated test waveform.
                    width = max(1, size // 100)
                    samples = out[:, 0]
                    windows = samples[:len(samples) // width * width].reshape(-1, width)
                    audible = np.flatnonzero(np.mean(windows * windows, axis=1) >= 0.008 ** 2)
                    if audible.size:
                        first = clock + offset + audible[0] * width / size
                        last = clock + offset + (audible[-1] + 1) * width / size
                        trial.setdefault("dac", first)
                        trial["last_scheduled"] = last
                        if "esc" in trial and trial["esc"] <= clock:
                            trial["after_esc_nonzero"] += 1

        def terminated():
            trial["device_finished"] = now()
            finish()

        stream = self.device.OutputStream(**{**options, "callback": measure,
                                            "finished_callback": terminated})
        trial.setdefault("stream_opened", now())
        info = self.device.query_devices(stream.device, "output")
        trial["output_host"] = self.device.query_hostapis(info["hostapi"])["name"]
        return stream


def run(count, timeout, legacy_output=False, legacy_input=False, pace_input=False, mandarin=False, voice_lab=False, stress_first=False, verify_reopen=False):
    import sounddevice
    args = re.search(r"-m amadeus.desktop ([^\r\n]+)",
                     (ROOT / ("Amadeus-Live2D-VoiceLab.cmd" if voice_lab else "Amadeus-Live2D.cmd")).read_text("ascii"))[1].split()
    preexisting = available()
    pcm_rows = tuple(fixtures())
    extra = mandarin_fixture() if mandarin else None
    data, errors = [], []
    reopened = {}
    private_marker = "隔离探针：不应在重开后看见这条合成文字。"
    with TemporaryDirectory(prefix="amadeus-desktop-voice-") as tmp:
        original = desktop.Window

        def window(root, session, style, **options):
            root.withdraw()
            dev = DeviceProbe(sounddevice)
            active = [None]
            recordings = []
            pcm = [None]
            warmup = {}
            frames = Queue()
            browser_probe = None
            original_voice = desktop.JapaneseVoice
            connection = http.client.HTTPConnection

            class TracedConnection(connection):
                def request(self, method, url, *args, **kwargs):
                    self.trace = active[0] if method == "POST" and url == "/api/chat" else None
                    if self.trace is not None:
                        self.trace["api_start"] = now()
                    return super().request(method, url, *args, **kwargs)

                def getresponse(self):
                    raw = super().getresponse()
                    mark = self.trace
                    if mark is None:
                        return raw
                    mark["api_header"] = now()
                    class Events:
                        status = raw.status
                        def close(self):
                            raw.close()
                        def __iter__(self):
                            prefix = ""
                            for line in raw:
                                try:
                                    packet = json.loads(line)
                                    content = packet.get("message",{}).get("content")
                                    if isinstance(content, str) and content:
                                        mark.setdefault("first_token", now())
                                        if "ja_closed" not in mark and len(prefix) <= 1024:
                                            prefix += content
                                            if closed_first_japanese(prefix) is not None:
                                                mark["ja_closed"] = now()
                                    if packet.get("done") is True:
                                        mark["api_done"] = now()
                                        for key in ("load_duration","prompt_eval_duration","eval_duration","prompt_eval_count","eval_count"):
                                            if isinstance(packet.get(key),int):
                                                mark[key] = packet[key]
                                except (ValueError,AttributeError):
                                    pass  # Production parser, not this probe, authorizes delivery.
                                yield line
                    return Events()
            from amadeus import session as session_module
            original_asr = session_module.Transcriber
            def build_voice(*a, **kw):
                warmup["begin"] = now()
                voice = original_voice(*a, **kw)
                synth = voice.generate
                model = voice.engine.model
                for graph in ("dp_ort", "text_enc_ort", "vector_est_ort", "vocoder_ort"):
                    unit = getattr(model,graph)
                    runner = unit.run
                    def graph_run(*args, _run=runner, _graph=graph, **kwargs):
                        mark = active[0]
                        t = now()
                        try:
                            return _run(*args, **kwargs)
                        finally:
                            if mark:
                                elapsed = mark.setdefault("graph_ms", {}).setdefault(_graph, [])
                                elapsed.append(round((now()-t)*1000, 1))
                                if _graph == "vector_est_ort" and len(args)>1:
                                    mark.setdefault("latent_frames", args[1]["noisy_latent"].shape[-1])
                    unit.run = graph_run
                def timed(text):
                    if "end" not in warmup and text == "こんにちは。":
                        try:
                            return synth(text)
                        finally:
                            warmup["end"] = now()
                    mark = active[0]
                    if mark:
                        mark.setdefault("tts_start", now())
                        mark.setdefault("tts_text_chars", len(text))
                        mark.setdefault("synth_lengths", []).append(len(text))
                    result = synth(text)
                    if mark:
                        mark.setdefault("pcm", now())
                        mark.setdefault("first_pcm_s",round(len(result)/voice.rate,3))
                    return result
                voice.generate = timed
                return voice

            def asr(*a, **kw):
                mark = active[0]
                mark["asr_load_begins"] = now()
                transcriber = original_asr(*a, **kw)
                mark["asr_loaded"] = now()
                return transcriber

            def synthetic(notify):
                assert pcm[0] is not None, "private mode unexpectedly opened a recorder"
                recordings.append(True)
                return HoldRecorder(notify, lambda callback: SyntheticInput(callback, pcm[0]))
            voice_patch = patch.object(desktop, "JapaneseVoice", build_voice)
            voice_patch.start()
            ui = original(root, session, style, **options)
            if legacy_input:
                ui.warm_capture = False
            assert ui.avatar and ui.voiced.get() and session.provider.model == GEMMA and style == "F1"
            assert Path(session.path).is_relative_to(Path(tmp))
            native_output = ui.speaker.sink
            native_output.driver = dev
            if legacy_output:
                native_output.prefer_wasapi = False

            def measure_output(samples, rate, ticket):
                mark = active[0]
                assert mark is not None
                dev.active = mark
                assert "line" in mark, "audio presented before valid bilingual line"
                mark.setdefault("sink_enter", now())
                try:
                    native_output(samples, rate, ticket)
                finally:
                    mark["sink_return"] = now()
                    dev.active = None
            ui.speaker.sink = measure_output

            def launch():
                nonlocal browser_probe
                a = ui.avatar
                a.profile = TemporaryDirectory(prefix="amadeus-voice-render-", ignore_cleanup_errors=True)
                argv = command(a.browser, a.profile.name, a.host.url, headless=True)
                argv[-1:-1] = ["--remote-debugging-port=0", "--window-size=540,700"]
                a.process = subprocess.Popen(argv, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                browser_probe = subprocess.Popen(
                    ["node", str(Path(__file__).with_name("live2d_probe.mjs")), a.profile.name, a.host.url],
                    stdout=subprocess.PIPE, text=True, encoding="utf-8")

                def receive():
                    offset = now() - time()
                    for line in browser_probe.stdout:
                        row = json.loads(line)
                        stamp = offset + row["sampled"] / 1000 if row["sampled"] else now()
                        frames.put((stamp, row))
                Thread(target=receive, daemon=True).start()

            handle = ui.handle
            def events(kind, value):
                mark = active[0]
                if mark and kind == "line":
                    mark.setdefault("line", now())
                    mark["lines"].append((now(), not ui.stopped))
                if mark and kind == "draft":
                    mark.setdefault("draft", now())
                handle(kind, value)
            ui.handle = events

            receipts = ui.speaker.notify
            def receipt(index, status):
                if active[0]:
                    active[0].setdefault("receipts", []).append((index,status))
                receipts(index, status)
            ui.speaker.notify = receipt

            history = []
            def pump():
                root.update()
                while True:
                    try:
                        when, row = frames.get_nowait()
                    except Empty:
                        break
                    if row["error"]:
                        raise AssertionError(row["error"])
                    history.append((when, row))
            def until(condition, seconds, message):
                deadline = now() + seconds
                while now() < deadline:
                    pump()
                    if condition():
                        return
                    sleep(.004)
                raise AssertionError(message)

            def row_count():
                with closing(sqlite3.connect(session.path, timeout=2)) as conn:
                    return conn.execute("SELECT count(*) FROM turns").fetchone()[0]

            def trial(i):
                original_rows = row_count()
                sample, keywords, language = extra if i == count else pcm_rows[i % len(pcm_rows)]
                mark = {"i": i + 1, "language": language,
                        "cancel_trial": i != count and i % len(FIXTURES) == 1, "lines": [],
                        "after_esc_nonzero": 0, "device_flags": []}
                active[0] = mark
                pcm[0] = sample
                def ms(key, earlier):
                    return round((mark[key] - mark[earlier])*1000, 1) if key in mark and earlier in mark else None
                try:
                    ui.press()
                    until(lambda: "录音中" in ui.status.get(), 3, "synthetic recorder not started")
                    if pace_input:
                        release_at = now() + len(sample) / (2 * RATE)
                        until(lambda: now() >= release_at, 15, "synthetic hold expired")
                    mark["release"] = now()
                    ui.release()
                    until(lambda: not ui.busy and bool(ui.entry.get()), 30, "no real ASR draft")
                    draft = ui.entry.get()
                    assert all(normalized(term) in normalized(draft) for term in keywords), "unexpected synthetic ASR"
                    assert row_count() == original_rows, "draft persisted before confirmation"
                    if mark["cancel_trial"]:
                        ui.entry.insert("end", INTERRUPT)
                    if not i and stress_first:
                        ui.entry.insert("end", "日本語で二つの文に分けて、最初に理由を説明し、次に身近な例を添えてください。")
                    jump = len(history)
                    mark["confirm"] = now()
                    ui.send_btn.invoke()
                    until(lambda: "dac" in mark, timeout, "no meaningful candidate on real output device")
                    until(lambda: now() >= mark["dac"] and any(t >= mark["confirm"] and row["mouth"] > .10 for t, row in history[jump:]),
                          4, "no visible avatar mouth during audio")
                    mark["mouth"] = next(t for t, row in history[jump:] if t >= mark["confirm"] and row["mouth"] > .10)
                    if mark["cancel_trial"]:
                        mark["esc"] = now()
                        previous_text = ui.log.get("1.0", "end")
                        ui.stop()
                        until(lambda: "sink_return" in mark and not ui.busy and
                              any(t >= mark["esc"] and row["mouth"] < .03 for t, row in history),
                              6, "Esc did not release audio/avatar/window")
                        settle = now() + .35
                        until(lambda: now() >= settle, 1, "stop interval not covered")
                        assert ui.log.get("1.0", "end") == previous_text, "stale text displayed after Esc"
                        assert mark["after_esc_nonzero"] == 0, "old samples submitted after Esc"
                        recent = [row["mouth"] for t, row in history if t > mark["esc"] + .24]
                        assert recent, "no fresh avatar sample after Esc"
                        mark["late_mouth_peak"] = round(max(recent), 3)
                        assert mark["late_mouth_peak"] < .10, "old avatar mouth retained after Esc"
                        mark["mouth_closed"] = next(t for t, row in history if t >= mark["esc"] and row["mouth"] < .03)
                    else:
                        until(lambda: not ui.busy and ui.index > 0 and len({n for n,status in mark.get("receipts", ()) if status == "drained"}) == ui.index,
                              60, "reply did not drain from actual audio")
                        assert row_count() == original_rows + 1
                        with closing(sqlite3.connect(session.path)) as conn:
                            result = conn.execute("SELECT answer FROM turns WHERE question=? AND status='done'", (draft + ("日本語で二つの文に分けて、最初に理由を説明し、次に身近な例を添えてください。" if not i and stress_first else ""),)).fetchone()
                        assert result and all(pair(result[0]))
                    mark["result"] = "ok"
                except Exception as exc:
                    mark["result"] = str(exc)
                    raise
                finally:
                    row = {"trial": mark["i"], "language": mark["language"], "cancel_trial": mark["cancel_trial"],
                           "result": mark.get("result", "interrupted"), "release_to_draft_ms": ms("draft", "release"),
                           "ASR_init_ms": ms("asr_loaded", "asr_load_begins"), "confirm_to_pair_ms": ms("line", "confirm"),
                           "pair_to_tts_ms": ms("tts_start", "line"), "tts_to_pcm_ms": ms("pcm", "tts_start"),
                           "pcm_to_candidate_DAC_ms": ms("dac", "pcm"), "confirm_to_candidate_DAC_ms": ms("dac", "confirm"),
                           "sink_to_open_ms": ms("stream_opened", "sink_enter"),
                           "open_to_callback_ms": ms("first_callback", "stream_opened"),
                           "callback_to_candidate_DAC_ms": ms("dac", "first_callback"),
                           "F1_startup_warmup_ms": (round((warmup["end"]-warmup["begin"])*1000, 1)
                                                  if i == 0 and "end" in warmup else None),
                           "confirm_to_avatar_sample_ms": ms("mouth", "confirm"), "Esc_to_sink_return_ms": ms("sink_return", "esc"),
                           "Esc_to_finished_callback_ms": ms("device_finished", "esc"), "Esc_to_last_scheduled_ms": ms("last_scheduled", "esc"),
                           "Esc_to_avatar_closed_ms": ms("mouth_closed", "esc"), "device_flags": mark["device_flags"], "output_host": mark.get("output_host"),
                           "late_mouth_peak": mark.get("late_mouth_peak"),
                           "api_first_token_ms": ms("first_token","api_start"),
                           "api_ja_to_done_ms": ms("api_done","ja_closed"),
                           "api_first_to_done_ms": ms("api_done","first_token"),
                           "api_load_ms": mark.get("load_duration",0) / 1e6,
                           "api_eval_tokens": mark.get("eval_count"),
                           "tts_text_chars": mark.get("tts_text_chars"),
                           "voice_blocks": ui.index, "synth_lengths": mark.get("synth_lengths",[]),
                           "latent_frames": mark.get("latent_frames"), "first_pcm_s": mark.get("first_pcm_s"),
                           "graph_ms": mark.get("graph_ms",{})}
                    data.append(row)
                    print(json.dumps(row, ensure_ascii=False), flush=True)
                    active[0] = None

            def execute():
                try:
                    until(lambda: not ui.busy and any(row.get("image") and "ParamMouthOpenY" in row["params"]
                           for _, row in history), 30, "actual Chromium avatar renderer not ready")
                    print(json.dumps({"existing_Ollama_before_test": preexisting,
                                      "audio": "default_device_estimated_DAC", "first_app_turn": "not_guaranteed_model_cold"}),
                          flush=True)
                    if verify_reopen:
                        prior_ticket = ui.speaker.ticket
                        ui.readiness_btn.invoke()
                        panel = ui.readiness_panel
                        panel.win.withdraw()
                        until(lambda: "已登记" in panel.model.get(),5,"real readiness did not find configured Gemma")
                        assert ui.speaker.ticket is prior_ticket and row_count() == 0
                        ui.close_readiness()
                    for i in range(count + bool(extra)):
                        trial(i)
                    pcm[0] = None
                    before = row_count()
                    ui.privacy.invoke()
                    until(lambda: not ui.busy and ui.private, 3, "could not switch to private")
                    ui.press()
                    assert len(recordings) == count + bool(extra) and not ui.voiced.get() and row_count() == before
                    if verify_reopen:
                        with closing(sqlite3.connect(session.path)) as db:
                            known = db.execute("SELECT question FROM turns WHERE status='done' ORDER BY rowid DESC LIMIT 1").fetchone()
                        assert known
                        ui.entry.insert(0,private_marker)
                        ui.send_btn.invoke()
                        until(lambda:not ui.busy and private_marker in ui.log.get("1.0","end"),4,
                              "private test conversation did not complete")
                        assert row_count() == before and not ui.voiced.get() and ui.index == 0
                        reopened.update(rows=before,known=known[0],avatar=ui.avatar.process)
                    print(json.dumps({"privacy_no_input_no_audio": True, "status": "ok", "trials": len(data)}), flush=True)
                except BaseException as exc:
                    errors.append(exc)
                finally:
                    if browser_probe and browser_probe.poll() is None:
                        browser_probe.terminate()
                        browser_probe.wait(4)
                    if browser_probe:
                        browser_probe.stdout.close()
                    ui.close()

            with patch.object(http.client,"HTTPConnection",TracedConnection), \
                    patch.object(session_module, "Transcriber", asr), patch.object(desktop, "HoldRecorder", synthetic), \
                    patch.object(ui.avatar, "show", launch):
                root.after(180, execute)
                root.mainloop()
            voice_patch.stop()
            return ui

        def patched_window(root, session, style, **options):
            ui = window(root, session, style, **options)
            root.mainloop = lambda: None
            return ui

        with patch.dict(os.environ, {"LOCALAPPDATA": tmp}), patch.object(sys, "argv", ["desktop", *args]), \
                patch.object(desktop, "Window", patched_window):
            desktop.main()
        if errors:
            raise errors[0]
        if verify_reopen:
            assert reopened["avatar"].poll() is not None, "old renderer remained alive after closing"
            def restart(root, session, style, **options):
                root.withdraw()
                ui = original(root, session, style, **options)
                def verify():
                    try:
                        deadline = now()+12
                        while ui.busy and now() < deadline:
                            root.update()
                            sleep(.008)
                        assert not ui.busy and not ui.private
                        assert ui.avatar and ui.readiness_btn["state"] == "normal"
                        assert ui.speaker.readiness()[1] == "untested"
                        assert Path(session.path).is_relative_to(Path(tmp))
                        with closing(sqlite3.connect(session.path)) as db:
                            count_after = db.execute("SELECT count(*) FROM turns").fetchone()[0]
                            leakage = db.execute("SELECT count(*) FROM turns WHERE question=?", (private_marker,)).fetchone()[0]
                        history = ui.log.get("1.0","end")
                        assert count_after == reopened["rows"] and not leakage
                        assert reopened["known"] in history and private_marker not in history
                        print(json.dumps({"restart":"ok","ordinary_rows":count_after,
                                          "private_rows":leakage,"previous_renderer_closed":True}),flush=True)
                    except BaseException as exc:
                        errors.append(exc)
                    finally:
                        ui.close()
                with patch.object(ui.avatar,"show",lambda:None):
                    root.after(160,verify)
                    root.mainloop()
                root.mainloop = lambda:None
                return ui
            with patch.dict(os.environ, {"LOCALAPPDATA":tmp}), patch.object(sys,"argv",["desktop",*args]), \
                    patch.object(desktop,"Window",restart):
                desktop.main()
            if errors:
                raise errors[0]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--play-synthetic", action="store_true", required=True)
    parser.add_argument("--trials", type=int, choices=range(3, 101), default=3, metavar="3…100")
    parser.add_argument("--timeout", type=int, choices=range(8, 151), default=125, metavar="8…150")
    parser.add_argument("--legacy-output", action="store_true", help="control: keep original PortAudio route")
    parser.add_argument("--legacy-input", action="store_true", help="control: load ASR after release")
    parser.add_argument("--pace-input", action="store_true", help="hold for duration of synthetic audio")
    parser.add_argument("--with-mandarin", action="store_true", help="append one WinRT Mandarin fixture")
    parser.add_argument("--voice-lab", action="store_true", help="use the opt-in VoiceLab launcher")
    parser.add_argument("--stress-first", action="store_true", help="append the same two-sentence request to the first turn")
    parser.add_argument("--verify-reopen", action="store_true", help="check readiness and reopen the same temporary history")
    opts = parser.parse_args()
    run(opts.trials, opts.timeout, opts.legacy_output, opts.legacy_input, opts.pace_input,
        opts.with_mandarin, opts.voice_lab, opts.stress_first, opts.verify_reopen)

