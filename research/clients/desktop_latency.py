"""Opt-in Windows playback benchmark; synthetic input, real local models/output.

Run via the repository venv with --play-synthetic. Does not open the mic,
record loopback, change volume, or read the user's conversation database.
"""
import argparse
import base64
from contextlib import closing
from gc import collect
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
from research.personality.model_trial import panel

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = (("ja", "雨が止んだあとに、水たまりが残るのはどうして？", ("水たまり",)),
            ("ja", "鉛筆で字が書けるのはなぜですか？", ("鉛筆",)),
            ("ja", "海の水はどうしてしょっぱいの？", ("海",)))
# Ensure a nontrivial answer during the stop trial; only an explicit UI click sends it.
INTERRUPT = "用两句话解释，不要提我之前的问题。"
BUDGET_QUESTION = "水たまりが低い場所に残る理由を、日本語一文と同じ内容の中国語一文で短く答えて。"
GROWTH = (
    "A sheet of tracing paper covers a sketch of an imaginary hill. "
    "The blue marker shows the shallow ditch, and a green marker shows the flat stone. "
    "Nothing here is a real appointment, plan, or personal fact. Do not refer to the sketch. ",
    "A diagram for a fictional science workbook uses a blank page, a glass of water and a pencil. "
    "The grid is decorative and mentions no real name, meeting, date, or commitment. "
    "The example is unrelated to the question, so do not include it in the answer. ",
)
BUDGET_TEXT = ("fresh_app", "warm_repeat", "growth_seed_1", "growth_seed_2", "grown_before_image",
               "same_question_after_image", "warm_after_image")
OLLAMA_NS = ("total_duration","load_duration","prompt_eval_duration","eval_duration")
OLLAMA_COUNTS = ("prompt_eval_count","prompt_eval_cached_count","eval_count")
JOURNEY = (
    ("choose_paper","zh","我想做一个纸灯罩。手边只有薄纸和灰卡纸，这两种材料怎么搭配比较好？",("灯罩","卡纸")),
    ("reinforce","ja","薄い紙だと形がくずれそう。机に置くなら、どこを補強したらいい？",("紙","補強")),
    ("shadow","zh","我想把它放在白墙旁边。能不能告诉我，距离近一点和远一点，光线会有什么变化？",("光线",)),
    ("interrupt","ja","落ち着いた照明にしたいな。紙を重ねるときと、一枚だけ使うときの違いを教えて。",("紙","一枚")),
    ("next_after_esc","zh","等一下，我们先不谈亮度。回到刚才的材料，这两种纸要分别放在哪里？",("材料",)),
    ("service_503","ja","置き場所を決める前に、影の変わり方を机で簡単に比べる方法はある？",("影","机")),
    ("wrap_up","zh","我明白了。先不用买新的材料，能不能把刚才讨论的步骤按先后顺序说一遍？",("材料","步骤")),
)
JOURNEY_ORDER = (0,1,2,3,4,5,None,6)


def resample(pcm, rate):
    pcm = np.asarray(pcm, dtype="float32").reshape(-1)
    resampled = np.interp(np.arange(0, len(pcm), rate / RATE), np.arange(len(pcm)), pcm)
    return np.clip(resampled * 32767, -32768, 32767).astype("<i2").tobytes()


def mandarin_fixture(text="为什么白纸在阳光下看着更亮？", keys=("白纸","阳光")):
    """An original fixture question, using a local installed zh-CN voice only."""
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
    $null,@($s.SynthesizeTextToStreamAsync($env:AMADEUS_SYNTH_SENTENCE)))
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
                       env={**os.environ, "AMADEUS_SYNTH_FIXTURE":str(target), "AMADEUS_SYNTH_SENTENCE":text},
                       check=True, timeout=20, capture_output=True,
                       creationflags=subprocess.CREATE_NO_WINDOW)
        with soundfile.SoundFile(target) as wave:
            rate = wave.samplerate
            pcm = wave.read(dtype="float32", always_2d=True).mean(axis=1)
            assert 0 < len(pcm) <= rate * 15
    return resample(pcm, rate), keys, "zh"


def fixtures(spec=FIXTURES):
    voice = JapaneseVoice()
    for language, text, keys in spec:
        if language=="zh":
            yield mandarin_fixture(text,keys)
        else:
            np.random.seed(41)
            pcm, _ = voice.engine.synthesize(text, voice_style=voice.style, lang=language,
                                             total_steps=5, speed=1.05)
            assert 0 < len(pcm) <= voice.rate * 15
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


def run(count, timeout, legacy_output=False, legacy_input=False, pace_input=False, mandarin=False, voice_lab=False,
        stress_first=False, verify_reopen=False, turn_budget=False, journey=False):
    import sounddevice
    args = re.search(r"-m amadeus.desktop ([^\r\n]+)",
                     (ROOT / ("Amadeus-Live2D-VoiceLab.cmd" if voice_lab else "Amadeus-Live2D.cmd")).read_text("ascii"))[1].split()
    preexisting = available()
    if turn_budget:
        count = len(BUDGET_TEXT)
    if journey:
        count = len(JOURNEY_ORDER)
    pcm_rows = tuple(fixtures(tuple(row[1:] for row in JOURNEY) if journey else FIXTURES))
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
            retry_question = None
            frames = Queue()
            browser_probe = None
            original_voice = desktop.JapaneseVoice
            connection = http.client.HTTPConnection

            class TracedConnection(connection):
                def request(self, method, url, *args, **kwargs):
                    self.trace = active[0] if method == "POST" and url == "/api/chat" else None
                    if self.trace is not None:
                        self.trace["api_start"] = now()
                        try:
                            body = json.loads(args[0] if args else kwargs["body"])
                            messages = body["messages"]
                            self.trace["request_shape"] = {
                                "messages":len(messages),
                                "assistant_messages":sum(row["role"]=="assistant" for row in messages),
                                "text_bytes":sum(len(row.get("content","").encode()) for row in messages),
                                "images":sum(len(row.get("images",())) for row in messages),
                            }
                        except (TypeError,ValueError,KeyError,IndexError):
                            pass  # Never retain or log the prompt.
                    if self.trace and self.trace.get("inject_503"):
                        self.trace["fixture_failure"] = True
                        return None
                    return super().request(method, url, *args, **kwargs)

                def getresponse(self):
                    if getattr(self,"trace",None) and self.trace.get("fixture_failure"):
                        class Unavailable:
                            status = 503
                            def close(self):
                                pass
                        return Unavailable()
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
                                        reason = packet.get("done_reason")
                                        mark["done_reason"] = reason if reason in ("stop","length","load") else None
                                        for key in (*OLLAMA_NS,*OLLAMA_COUNTS):
                                            if type(packet.get(key)) is int and packet[key] >= 0:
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
                if mark and kind == "error":
                    mark.setdefault("error_shown", now())
                    mark["error_verified"] = value.startswith("Ollama HTTP 503")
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

            def api_report(mark):
                fields = {"api_done": "api_done" in mark, "api_done_reason":mark.get("done_reason"),
                          "request_shape":mark.get("request_shape")}
                fields.update({key.removesuffix("_duration")+"_ms":
                               round(mark[key]/1e6,3) if key in mark else None for key in OLLAMA_NS})
                fields.update({key:mark.get(key) for key in OLLAMA_COUNTS})
                return fields

            def latest_turn():
                with closing(sqlite3.connect(session.path)) as conn:
                    return conn.execute("SELECT question,status,answer FROM turns ORDER BY rowid DESC LIMIT 1").fetchone()

            def trial(i):
                nonlocal retry_question
                original_rows = row_count()
                source = JOURNEY_ORDER[i] if journey else None
                reusing = journey and source is None
                fixture_503 = journey and source == 5
                if journey:
                    sample, keywords, language = pcm_rows[source] if not reusing else (None,(),"ja")
                    case = JOURNEY[source][0] if not reusing else "manual_retry"
                    cancel = source == 3
                else:
                    sample, keywords, language = extra if i == count else pcm_rows[0 if turn_budget else i % len(pcm_rows)]
                    case = BUDGET_TEXT[i] if turn_budget else "standard"
                    cancel = i == 6 if turn_budget else i != count and i % len(FIXTURES) == 1
                mark = {"i": i + 1, "language": language, "case":case,
                        "cancel_trial": cancel, "inject_503":fixture_503,
                        "lines": [], "after_esc_nonzero": 0, "device_flags": []}
                active[0] = mark
                pcm[0] = sample
                def ms(key, earlier):
                    return round((mark[key] - mark[earlier])*1000, 1) if key in mark and earlier in mark else None
                try:
                    if not reusing:
                        ui.press()
                        until(lambda: "录音中" in ui.status.get(), 3, "synthetic recorder not started")
                        if pace_input:
                            release_at = now() + len(sample) / (2 * RATE)
                            until(lambda: now() >= release_at, 17, "synthetic hold expired")
                        mark["release"] = now()
                        ui.release()
                        until(lambda: not ui.busy and bool(ui.entry.get()), 30, "no real ASR draft")
                        draft = ui.entry.get()
                        assert all(normalized(term) in normalized(draft) for term in keywords), "unexpected synthetic ASR"
                    else:
                        assert retry_question and ui.entry.get()==retry_question, "failed local draft not offered"
                    assert row_count() == original_rows, "draft persisted before confirmation"
                    if turn_budget:
                        question = (GROWTH[i-2] * 3 if i in (2,3) else "") + BUDGET_QUESTION
                        ui.entry.delete(0,"end")
                        ui.entry.insert(0,question)
                    else:
                        if mark["cancel_trial"] and not journey:
                            ui.entry.insert("end", INTERRUPT)
                        if not i and stress_first:
                            ui.entry.insert("end", "日本語で二つの文に分けて、最初に理由を説明し、次に身近な例を添えてください。")
                        question = ui.entry.get()
                    jump = len(history)
                    mark["confirm"] = now()
                    ui.send_btn.invoke()
                    if fixture_503:
                        until(lambda:not ui.busy,10,"local HTTP failure did not restore the controls")
                        assert mark.get("error_verified") and mark["fixture_failure"]
                        assert latest_turn()==(question,"failed","") and row_count()==original_rows+1
                        assert ui.entry.get()==question and "草稿已放回" in ui.status.get()
                        settle = now()+.25
                        until(lambda:now()>=settle,1,"not enough time to see unexpected retry")
                        assert not mark["lines"] and "dac" not in mark and row_count()==original_rows+1
                        retry_question = question
                        mark["result"] = "expected_http_503"
                        return
                    until(lambda: "dac" in mark or (not ui.busy and "error_shown" in mark), timeout,
                          "no meaningful candidate on real output device")
                    assert "dac" in mark, "real local request failed visibly"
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
                        result = latest_turn()
                        assert result and result[:2]==(question,"done") and all(pair(result[2]))
                    if journey and i >= 2:
                        assert mark["request_shape"]["assistant_messages"] >= 1, "missing normal turn context"
                    if journey or turn_budget:
                        assert mark.get("done_reason")=="stop" and mark["request_shape"]["images"]==0, (
                            "text trial did not finish the expected local-only text request")
                    mark["result"] = "ok"
                except Exception as exc:
                    mark["result"] = str(exc)
                    if not (turn_budget or journey):
                        raise
                    ui.stop()
                    # Only the expected service-failure step may carry an edit into a retry.
                    ui.entry.delete(0,"end")
                    until(lambda:not ui.busy,8,"failed turn did not release the window")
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
                           "api_start_to_done_ms": ms("api_done","api_start"),
                           "case": mark["case"], "fixture_http_503":bool(mark.get("fixture_failure")),
                           "error_to_ui_ms":ms("error_shown","confirm"),
                           **api_report(mark),
                           "tts_text_chars": mark.get("tts_text_chars"),
                           "voice_blocks": ui.index, "synth_lengths": mark.get("synth_lengths",[]),
                           "latent_frames": mark.get("latent_frames"), "first_pcm_s": mark.get("first_pcm_s"),
                           "graph_ms": mark.get("graph_ms",{})}
                    data.append(row)
                    print(json.dumps(row, ensure_ascii=False), flush=True)
                    active[0] = None

            def image_trial():
                mark = {"lines":[]}
                active[0] = mark
                image = Path(tmp)/"synthetic-panel.png"
                image.write_bytes(panel(False))
                original_rows = row_count()
                ui.voiced.set(False)
                found = False
                try:
                    ui.entry.insert(0,"读出顶部数字和高柱的颜色及左右位置。")
                    with patch.object(desktop.filedialog,"askopenfilename",return_value=str(image)):
                        ui.picture_btn.invoke()
                    windows = [item for item in root.winfo_children() if isinstance(item,tk.Toplevel)]
                    dialog = next(item for item in windows if item.title()=="分享一张图片给本机 Gemma")
                    dialog.withdraw()
                    confirm = next(w for w in dialog.winfo_children() if isinstance(w,tk.Button)
                                   and w.cget("text")=="发送图片并保存问答")
                    mark["confirm"] = now()
                    confirm.invoke()
                    until(lambda:not ui.busy,timeout,"image trial timed out")
                    with closing(sqlite3.connect(session.path)) as conn:
                        new = conn.execute("SELECT status,answer FROM turns ORDER BY rowid DESC LIMIT 1").fetchone()
                    found = bool(row_count()==original_rows+1 and new and new[0]=="done"
                                 and mark.get("done_reason")=="stop" and mark["request_shape"]["images"]==1
                                 and all(w in new[1] for w in ("27","红","左")))
                    assert found, "real image did not return the fixture label"
                finally:
                    print(json.dumps({"case":"image","result":"ok" if found else "failed",
                                      "confirm_to_done_ms":round((mark["api_done"]-mark["confirm"])*1000,1)
                                      if "api_done" in mark else None,**api_report(mark)}),flush=True)
                    active[0] = None
                    ui.voiced.set(True)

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
                        if turn_budget and i == 5:
                            image_trial()
                        trial(i)
                    pcm[0] = None
                    before = row_count()
                    ui.privacy.invoke()
                    until(lambda: not ui.busy and ui.private, 3, "could not switch to private")
                    ui.press()
                    expected_holds = len(JOURNEY) if journey else count+bool(extra)
                    assert len(recordings) == expected_holds and not ui.voiced.get() and row_count() == before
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
                    failures = {"expected_http_503"} if journey else set()
                    failed = sum(row["result"] not in ({"ok"}|failures) for row in data)
                    expected_faults = sum(row["result"]=="expected_http_503" for row in data)
                    assert expected_faults==int(journey), "did not exercise the intended recoverable local fault"
                    print(json.dumps({"privacy_no_input_no_audio": True, "status": "ok" if not failed else "failed_trials",
                                      "trials":len(data),"failed_trials":failed,"instrumented_faults":expected_faults}),
                          flush=True)
                    if failed:
                        raise AssertionError("one or more measured text trials failed")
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
            collect()  # retire the first Tk on its creating thread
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
    parser.add_argument("--turn-budget",action="store_true", help="fixed seven text turns and one explicit synthetic image")
    parser.add_argument("--journey",action="store_true", help="natural mixed Mandarin/Japanese, one fixture 503 and explicit retry")
    opts = parser.parse_args()
    if (opts.turn_budget or opts.journey) and (opts.with_mandarin or opts.stress_first):
        parser.error("scenario benchmarks use their own fixed questions")
    if opts.turn_budget and opts.journey:
        parser.error("choose one benchmark scenario")
    run(opts.trials, opts.timeout, opts.legacy_output, opts.legacy_input, opts.pace_input,
        opts.with_mandarin, opts.voice_lab, opts.stress_first, opts.verify_reopen, opts.turn_budget, opts.journey)

