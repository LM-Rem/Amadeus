"""Default fixed-voice window; real Tk and Speaker. Never access physical I/O."""
import gc
from queue import Queue
from threading import Event
import tkinter as tk
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from amadeus import desktop

SENTINEL = "PRIVATE_EXCEPTION_SHOULD_NOT_APPEAR"


class DesktopVoiceFaultTest(unittest.TestCase):
    def setUp(self):
        self.root = tk.Tk()
        self.root.withdraw()
        self.requests = []
        self.played = []
        self.receipts = Queue()
        self.fault = None
        self.hold_output = None
        self.events = Queue()
        self.checked_stage = {"load": "固定声未能加载", "synthesis": "未能合成这段日语",
                              "output": "播放器未确认输出完成"}
        def request(*args, **kwargs):
            self.requests.append(args)
            return Event()
        self.session = SimpleNamespace(provider=desktop.Ollama(desktop.GEMMA), motion=False, persona="synthetic",
                                       events=self.events, request=request)
        def broken(stage):
            if self.fault == stage:
                raise RuntimeError(SENTINEL)
        class Voice:
            rate = 16000
            def __init__(inner, style):
                self.assertEqual(style, "F1")
                broken("load")
            def prime(inner, cancelled):
                pass
            def generate(inner, text):
                broken("synthesis")
                return text
        def sink(text, rate, ticket):
            if self.hold_output and not self.hold_output.wait(4):
                raise AssertionError("fixture was not released")
            broken("output")
            self.played.append(text)
        # Hold warmup until fault injection is selected, so a load error is genuine.
        # No network, model, avatar, audio input, output or real storage is involved.
        worker = desktop.Speaker
        def speaker(notify, factory, **kwargs):
            kwargs["warmup"] = False
            kwargs["sink"] = sink
            return worker(lambda i, outcome: self.receipts.put((i,outcome)), factory, **kwargs)
        self.ctx = patch.multiple(desktop, Speaker=speaker, JapaneseVoice=Voice,
                                  attach_window_layout=lambda *args, **kwargs: None)
        self.ctx.start()
        try:
            self.ui = desktop.Window(self.root, self.session, "F1", live2d=True)
        finally:
            self.ctx.stop()
        # The factory resolves desktop.JapaneseVoice lazily in the worker.
        self.vpatch = patch.object(desktop, "JapaneseVoice", Voice)
        self.vpatch.start()
        self.ui.handle("ready", None)

    def tearDown(self):
        if self.hold_output:
            self.hold_output.set()
        self.ui.close()
        self.ui.speaker.close()
        self.assertFalse(self.ui.speaker.worker.is_alive())
        self.vpatch.stop()
        self.ui = self.session = self.root = None
        gc.collect()

    def tick(self):
        self.root.after_cancel(self.ui.poll_timer)
        self.ui.poll()

    def submit_first(self, stage):
        self.fault = stage
        ui = self.ui
        ui.entry.insert(0, "这是合成的测试问题。")
        ui.send_btn.invoke()
        self.assertTrue(ui.busy)
        self.assertEqual([a[0] for a in self.requests].count("send"), 1)
        ui.handle("line", "一番。｜第一项。")

    def begin(self, stage):
        self.submit_first(stage)
        self.assertEqual(self.receipts.get(timeout=4), (1, "unavailable"))
        self.tick()
        return self.ui.ticket

    def finish(self):
        self.ui.handle("speech_complete", None)
        self.ui.handle("ready", self.ui.stop_event)

    def text(self):
        return self.ui.log.get("1.0", "end")

    def check_recovery(self, stage):
        ticket = self.begin(stage)
        ui = self.ui
        note = self.checked_stage[stage]
        self.assertEqual(ui.speaker.failure_stage(ticket), stage)
        self.assertEqual(self.text().count(note), 1)
        self.assertNotIn(SENTINEL, self.text() + ui.status.get())
        self.assertEqual(ui.status.get(), desktop.VOICE_WAIT)
        self.assertEqual(ui.resume_btn.cget("state"), "disabled")
        ui.handle("audio_error", ticket)
        self.assertEqual(self.text().count(note), 1)
        self.finish()
        self.assertEqual(ui.status.get(), desktop.VOICE_RETRY)
        self.assertEqual(ui.resume_btn.cget("text"), "重试朗读")
        self.assertEqual(ui.resume_btn.cget("state"), "normal")
        self.assertFalse(self.played)
        self.fault = None
        ui.resume_btn.invoke()
        self.assertIsNone(ui.speaker.failure_stage(ticket))
        self.assertEqual(self.receipts.get(timeout=4), (1, "drained"))
        self.tick()
        self.assertEqual(ui.status.get(), "本轮朗读已完成")
        self.assertEqual(self.played, ["一番。"])
        self.assertEqual([a[0] for a in self.requests].count("send"), 1)
        ui.handle("audio_error", ticket)
        self.assertEqual(ui.status.get(), "本轮朗读已完成")
        self.assertEqual(self.text().count(note), 1)

    def test_first_block_voice_load(self):
        self.check_recovery("load")

    def test_first_block_synthesis(self):
        self.check_recovery("synthesis")

    def test_first_block_output(self):
        self.check_recovery("output")

    def test_no_retry_for_incomplete_reply(self):
        self.begin("output")
        self.ui.handle("ready", self.ui.stop_event)
        self.assertEqual(self.ui.resume_btn.cget("state"), "disabled")
        self.assertNotIn("可点", self.ui.status.get())
        self.assertNotIn("等答复结束", self.ui.status.get())
        self.assertEqual(self.played, [])

    def test_duplicate_notice_and_ready_preserve_newer_ui_status(self):
        ticket = self.begin("synthesis")
        self.ui.status.set("另一个本机操作")
        self.ui.handle("audio_error", ticket)
        self.finish()
        self.assertEqual(self.ui.status.get(), "另一个本机操作")
        self.assertEqual(self.ui.resume_btn.cget("state"), "normal")

    def test_late_notice_after_escape_is_ignored(self):
        ticket = self.begin("output")
        self.ui.stop()
        before = (self.text(), self.ui.status.get())
        self.ui.handle("audio_error", ticket)
        self.assertEqual((self.text(), self.ui.status.get()), before)
        self.assertEqual(self.ui.resume_btn.cget("state"), "disabled")

    def test_output_then_synthesis_then_load_not_confused_by_old_readiness(self):
        self.begin("output")
        self.finish()
        self.fault = "synthesis"  # Output fault kept the previously healthy voice.
        self.ui.resume_btn.invoke()
        self.assertEqual(self.receipts.get(timeout=4), (1, "unavailable"))
        self.tick()
        self.assertEqual(self.ui.speaker.failure_stage(self.ui.ticket), "synthesis")
        self.assertEqual(self.ui.speaker.readiness(), ("failed", "failed"))
        self.fault = "load"
        self.ui.resume_btn.invoke()
        self.assertEqual(self.receipts.get(timeout=4), (1, "unavailable"))
        self.tick()
        self.assertEqual(self.ui.speaker.failure_stage(self.ui.ticket), "load")
        self.assertEqual(self.ui.speaker.readiness(), ("failed", "failed"))
        for note in self.checked_stage.values():
            self.assertEqual(self.text().count(note), 1)


    def test_fault_delivered_after_reply_finished(self):
        self.hold_output = Event()
        self.submit_first("output")
        self.finish()
        self.assertEqual(self.ui.resume_btn.cget("state"), "disabled")
        self.hold_output.set()
        self.assertEqual(self.receipts.get(timeout=4), (1, "unavailable"))
        self.tick()
        self.assertEqual(self.ui.status.get(), desktop.VOICE_RETRY)
        self.assertEqual(self.ui.resume_btn.cget("state"), "normal")
        self.assertEqual(self.text().count(self.checked_stage["output"]), 1)

    def test_retry_only_the_block_without_receipt(self):
        self.submit_first(None)
        self.assertEqual(self.receipts.get(timeout=4), (1, "drained"))
        self.fault = "output"
        self.ui.handle("line", "二番。｜第二项。")
        self.assertEqual(self.receipts.get(timeout=4), (2, "unavailable"))
        self.tick()
        self.finish()
        self.fault = None
        self.ui.resume_btn.invoke()
        self.assertEqual(self.receipts.get(timeout=4), (2, "drained"))
        self.tick()
        self.assertEqual(self.played, ["一番。", "二番。"])
        self.assertEqual([a[0] for a in self.requests].count("send"), 1)

    def test_delayed_fault_does_not_return_after_mute_or_private(self):
        ticket = self.begin("synthesis")
        ui = self.ui
        ui.voiced.set(False)
        ui.mute()
        self.assertIsNone(ui.speaker.failure_stage(ticket))
        before = self.text(), ui.status.get()
        ui.handle("audio_error", ticket)
        self.assertEqual((self.text(), ui.status.get()), before)
        ui.handle("private", True)
        before = self.text(), ui.status.get()
        ui.handle("audio_error", ticket)
        self.assertEqual((self.text(), ui.status.get()), before)
        self.assertEqual(ui.resume_btn.cget("state"), "disabled")
