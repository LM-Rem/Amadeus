"""Actual hidden Windows Tk, real motion DLL and six-number host encoding, no devices."""
from ctypes import c_float
import gc
import json
from pathlib import Path
from queue import Queue
from threading import Event
from time import monotonic, sleep
from types import SimpleNamespace
import tkinter as tk
import unittest
from unittest.mock import patch

from amadeus import avatar, desktop
from amadeus.capture import HoldRecorder
from amadeus.motion import Affect, Clip, IDLE, LISTEN, THINK

POSE_T = 1100


class MemoryHost:
    """Use the actual payload codec but no HTTP socket, browser or assets."""
    update = avatar.AvatarHost.update
    reset = avatar.AvatarHost.reset

    def __init__(self, files):
        if files:
            raise AssertionError("Numeric fixture must not receive renderer assets")
        self.reset()

    def close(self):
        pass


class Input:
    def __init__(self, fail):
        self.entered = Event()
        self.gate = Event()
        self.closed = Event()
        self.fail = fail

    def start(self):
        self.entered.set()
        if not self.gate.wait(6):
            raise AssertionError("fixture did not release synthetic open")
        if self.fail:
            raise OSError("synthetic permission refusal")

    def abort(self):
        pass

    def close(self):
        self.closed.set()


class Live2DFeedback(unittest.TestCase):
    def setUp(self):
        self.root = tk.Tk()
        self.root.attributes("-alpha",0)
        self.staged = []
        self.errors = []
        self.requests = []
        self.primes = []
        self.recorders = []
        self.root.report_callback_exception = lambda _typ,exc,_tb:self.errors.append(exc)

        def request(*args, **kwargs):
            self.requests.append(args)
            return Event()

        session = SimpleNamespace(provider=desktop.Ollama(desktop.GEMMA),motion=True,persona="synthetic",
                                  events=Queue(),request=request,prepare_capture=lambda:self.primes.append(True))
        fake_browser = SimpleNamespace(poll=lambda:None,terminate=lambda:None,wait=lambda **kw:None)
        class SilentVoice:
            def __init__(inner, style):
                if style!="F1":
                    raise AssertionError("Original voice selection changed")
            def prime(inner, _stop):
                pass
        def recorder(callback):
            if not self.staged or not getattr(self,"next_stream",None):
                raise AssertionError("Unexpected capture gesture")
            input_path, self.next_stream = self.next_stream, None
            value = HoldRecorder(callback,factory=lambda _callback:input_path)
            self.recorders.append(value)
            return value
        def show(model):
            model.process = fake_browser
        # Keep device substitutes active across all later Tk callbacks.
        self.enterContext(patch.multiple(desktop,JapaneseVoice=SilentVoice,HoldRecorder=recorder))
        with patch.object(desktop,"attach_window_layout",return_value=None), \
             patch.object(avatar,"prepare_avatar",return_value=(Path("fixture.exe"),{})), \
             patch.object(avatar,"AvatarHost",MemoryHost), patch.object(avatar.Avatar,"show",show):
            self.ui = desktop.Window(self.root,session,live2d=True)
            self.model = self.ui.avatar
            self.model.process = fake_browser
            self.ui.handle("ready",None)
            self.wait(lambda:not self.ui.busy)
        self.assertIsNotNone(self.model)
        self.assertIs(self.model.output, self.ui.avatar_output)
        self.assertIsInstance(self.model.host,MemoryHost)

    def tearDown(self):
        for stream in self.staged:
            stream.gate.set()
        self.ui.close()
        self.ui.speaker.close()
        for capture in self.recorders:
            capture.worker.join(2)
            self.assertFalse(capture.worker.is_alive())
        self.assertFalse(self.ui.speaker.worker.is_alive())
        self.model = self.ui = self.root = None
        gc.collect()

    def wait(self, predicate):
        end = monotonic()+4
        while monotonic()<end:
            self.root.update()
            if self.errors:
                raise self.errors[0]
            if predicate():
                return
            sleep(.005)
        self.fail("Tk flow timed out: "+self.ui.status.get())

    def begin(self, fail=False):
        stream = Input(fail)
        self.staged.append(stream)
        self.next_stream = stream
        self.ui.press()
        self.assertTrue(stream.entered.wait(2))
        return stream, self.ui.recorder

    def sample(self):
        # Same frame phase for each state, to distinguish pose from blink/idle time.
        self.root.after_cancel(self.model.tick_id)
        self.model.started = 10
        self.model.changed = 10
        with patch.object(avatar,"perf_counter",return_value=11.1001):
            self.model.tick()
        value = json.loads(self.model.host.pose)
        self.assertEqual(len(value),6)
        self.assertTrue(all(type(n) in (int,float) for n in value))
        return value

    def expected(self, state):
        return avatar.numeric_pose(self.model.output.controller.pose(POSE_T,state,Affect()))

    def confirm(self, stream):
        stream.gate.set()
        self.wait(lambda:"● 录音中" in self.ui.status.get())

    def test_confirmed_capture_and_transcription_have_distinct_numeric_poses(self):
        stream, recorder = self.begin()
        waiting = self.sample()
        self.assertIn("正在打开麦克风",self.ui.status.get())
        self.assertEqual(self.ui.activity(), IDLE)
        self.assertEqual(waiting,self.expected(IDLE))
        self.assertFalse(self.primes)
        self.confirm(stream)
        listening = self.sample()
        self.assertEqual(self.ui.activity(),LISTEN)
        self.assertEqual(listening,self.expected(LISTEN))
        self.assertNotEqual(waiting[3],listening[3])  # Model has actual eyeball-X binding.
        self.assertEqual(self.primes,[True])
        # Synthetic bytes stay in this fake input path, never in host payload.
        recorder.data.extend(bytes(8000))
        self.ui.release()
        self.assertEqual(self.sample(),self.expected(IDLE))
        self.wait(lambda:self.ui.recorder is None and self.ui.action=="pcm")
        thinking = self.sample()
        self.assertEqual(thinking,self.expected(THINK))
        self.assertNotEqual(listening[4],thinking[4])
        self.assertTrue(any(args[0]=="pcm" for args in self.requests))
        recorder.data.clear()

    def test_open_failure_and_late_acknowledgement_do_not_fake_listening(self):
        bad, obsolete = self.begin(fail=True)
        self.assertEqual(self.sample(),self.expected(IDLE))
        bad.gate.set()
        self.wait(lambda:self.ui.recorder is None)
        self.assertIn("麦克风不可用",self.ui.status.get())
        self.assertEqual(self.sample(),self.expected(IDLE))
        pending, actual = self.begin()
        self.assertIsNot(actual,obsolete)
        self.ui.handle("listening",obsolete)
        self.assertEqual(self.sample(),self.expected(IDLE))
        self.assertFalse(self.primes)
        self.ui.release()
        pending.gate.set()
        self.wait(lambda:self.ui.recorder is None)
        self.ui.handle("listening",actual)
        self.assertEqual(self.sample(),self.expected(IDLE))
        self.assertFalse(self.primes)

    def test_cancel_stale_mouth_and_private_hold_guard(self):
        self.ui.ticket = self.ui.speaker.ticket
        clip = Clip(self.ui.ticket,(c_float*16)(*[.7]*16),16000)
        clip.sync(0,2400,0,1.)
        self.model.output.active = clip
        self.model.output.clock = lambda:1.04
        self.assertGreater(self.sample()[0],.5)
        self.ui.stop()
        self.assertEqual(self.sample(),self.expected(IDLE))
        # Scheduling a late driver note cannot restore the old output cursor.
        clip.sync(0,2400,0,1.01)
        self.assertEqual(self.sample()[0],0)
        stream, actual = self.begin()
        self.confirm(stream)
        self.assertEqual(self.sample(),self.expected(LISTEN))
        self.ui.stop()
        self.assertEqual(self.sample(),self.expected(IDLE))
        self.wait(lambda:self.ui.recorder is None)
        self.ui.handle("private",True)
        self.ui.handle("listening",actual)
        self.ui.press()
        self.assertIsNone(self.ui.recorder)
        self.assertEqual(self.sample(),list(avatar.NEUTRAL))
        self.assertEqual(len(self.recorders),1)
