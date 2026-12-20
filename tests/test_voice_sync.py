"""Actual desktop replay controls and Speaker; all speech/output are synthetic."""
import gc
from queue import Queue
from threading import Event
from types import SimpleNamespace
import tkinter as tk
import unittest
from unittest.mock import patch

from amadeus import desktop
from amadeus.phone import Outputs

DONE = "本轮朗读已完成"
SECOND, THIRD = "二番。", "三番。"


class VoiceSyncTest(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError:
            self.skipTest("Tk display unavailable")
        self.root.withdraw()
        session = SimpleNamespace(provider=desktop.Ollama(), motion=False, persona="synthetic",
                                  events=Queue(), request=lambda *args: Event())
        with patch.object(desktop, "attach_window_layout", return_value=None):
            self.ui = desktop.Window(self.root, session)
        self.ui.voiced.set(True)
        self.ui.busy, self.ui.action = False, "send"
        self.ui.ticket = self.ui.speaker.cancel()
        self.ui.speaker.factory = lambda: SimpleNamespace(rate=16000, generate=lambda text: text)
        self.started, self.receipts = Queue(), Queue()
        self.gates = {text: Event() for text in (SECOND, THIRD)}
        self.failing_text = None

        def sink(text, _rate, _ticket):
            self.started.put(text)
            if not self.gates[text].wait(4):
                raise AssertionError("test sink timed out")
            if text == self.failing_text:
                raise OSError("synthetic output failure")

        self.ui.speaker.sink = sink
        self.ui.speaker.notify = lambda i, result: self.receipts.put((i, result))

    def tearDown(self):
        for gate in self.gates.values():
            gate.set()
        self.ui.close()
        self.ui.speaker.close()
        self.ui.speaker.notify = self.ui.speaker.sink = self.ui.speaker.on_failure = None
        self.ui = self.root = None
        gc.collect()  # Dispose Tcl variables on the GUI thread before the next test's worker starts.

    def tick(self):
        # Run exactly one real Tk event-queue drain without depending on OS timing.
        self.root.after_cancel(self.ui.poll_timer)
        self.ui.poll()

    def begin(self):
        plan = self.ui.resume
        plan.reset(True)
        for n, text in enumerate(("一番。", SECOND, THIRD), 1):
            plan.add(n, text)
        plan.finish()
        plan.pause({1})
        self.ui.update_resume()
        self.ui.resume_btn.invoke()
        self.assertEqual(self.started.get(timeout=3), SECOND)

    def drain(self, text, i, result="drained"):
        self.gates[text].set()
        self.assertEqual(self.receipts.get(timeout=3), (i, result))
        self.tick()

    def test_resume_only_completes_on_last_drain(self):
        self.begin()
        self.assertEqual(self.ui.status.get(), "继续朗读未确认的语句")
        self.drain(SECOND, 2)
        self.assertEqual(self.started.get(timeout=3), THIRD)
        self.assertNotEqual(self.ui.status.get(), DONE)
        self.drain(THIRD, 3)
        self.assertEqual(self.ui.speaker.drained_for(self.ui.ticket), {2, 3})
        self.assertEqual(self.ui.status.get(), DONE)

    def test_failed_last_block_completes_only_after_explicit_retry(self):
        self.begin()
        self.failing_text = THIRD
        self.drain(SECOND, 2)
        self.assertEqual(self.started.get(timeout=3), THIRD)
        self.drain(THIRD, 3, "unavailable")
        self.assertEqual(self.ui.resume_btn.cget("text"), "重试朗读")
        self.assertNotEqual(self.ui.status.get(), DONE)
        self.failing_text = None
        self.ui.resume_btn.invoke()
        self.assertEqual(self.started.get(timeout=3), THIRD)
        self.assertEqual(self.receipts.get(timeout=3), (3, "drained"))
        self.tick()
        self.assertEqual(self.ui.speaker.drained_for(self.ui.ticket), {3})
        self.assertEqual(self.ui.status.get(), DONE)

    def test_escape_after_drains_before_tk_poll_wins(self):
        self.begin()
        self.gates[SECOND].set()
        self.assertEqual(self.started.get(timeout=3), THIRD)
        self.gates[THIRD].set()
        self.assertEqual([self.receipts.get(timeout=3) for _ in range(2)],
                         [(2, "drained"), (3, "drained")])
        self.ui.stop()
        self.tick()
        self.assertEqual(self.ui.status.get(), "已停止朗读")

    def test_mute_while_sink_owns_output_is_not_completion(self):
        self.begin()
        self.ui.voice.invoke()
        self.assertFalse(self.ui.voiced.get())
        self.assertEqual(self.ui.status.get(), "已停止朗读")
        self.gates[SECOND].set()
        with self.ui.speaker.condition:
            self.assertTrue(self.ui.speaker.condition.wait_for(self.ui.speaker.output_idle, timeout=3))
        self.tick()
        self.assertEqual(self.ui.status.get(), "已停止朗读")
        self.assertTrue(self.receipts.empty())

    def test_phone_handoff_cannot_complete_local_replay(self):
        self.begin()
        self.drain(SECOND, 2)
        self.assertEqual(self.started.get(timeout=3), THIRD)
        output = Outputs(self.ui.speaker, clock=lambda: 0)  # Local lease only, no Bridge/socket.
        self.assertIsNone(output.take())  # The sink still owns the output, despite cancellation.
        self.gates[THIRD].set()
        lease = output.take()
        self.assertIsNotNone(lease)
        self.assertFalse(output.pc_active)
        self.ui.status.set("播放权已归还手机")
        self.tick()
        self.assertEqual(self.ui.speaker.drained_for(self.ui.ticket), {2})
        self.assertEqual(self.ui.status.get(), "播放权已归还手机")

    def test_unrelated_status_is_not_overwritten(self):
        self.begin()
        self.ui.status.set("用户已执行其他操作")
        self.drain(SECOND, 2)
        self.assertEqual(self.started.get(timeout=3), THIRD)
        self.drain(THIRD, 3)
        self.assertEqual(self.ui.status.get(), "用户已执行其他操作")

