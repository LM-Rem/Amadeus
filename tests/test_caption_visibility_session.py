"""Withdrawal suppresses transient captions, never the ordinary written conversation."""
from contextlib import ExitStack, closing
import gc
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from threading import Event, current_thread, main_thread
from time import monotonic, sleep
import tkinter as tk
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from weakref import ref

from amadeus import desktop
from amadeus.local import GEMMA, Ollama
from amadeus.session import Session


QUESTION="请描写测试中的晨光。"
REPLIES=("朝の光がやわらかい。｜晨光很柔和。",
         "影がゆっくり伸びる。｜树影缓缓拉长。",
         "道の先まで明るい。｜小路尽头也亮了。")


class GatedOllama(Ollama):
    def __init__(self):
        super().__init__(GEMMA)
        self.hidden_ready=Event()
        self.new_ready=Event()
        self.calls=0

    def stream_with_preview(self, body, emit, _preview, cancelled):
        self.calls+=1
        emit(REPLIES[0]+"\n")
        for ready,line in ((self.hidden_ready,REPLIES[1]),(self.new_ready,REPLIES[2])):
            if not ready.wait(5):
                raise RuntimeError("synthetic reply gate expired")
            if cancelled.is_set():
                raise KeyboardInterrupt()
            emit(line+"\n")

    def release(self):
        self.hidden_ready.set()
        self.new_ready.set()


class CaptionVisibilitySessionTest(unittest.TestCase):
    def test_unmapped_reply_preserves_history_without_replaying_hidden_caption(self):
        self.assertIs(current_thread(),main_thread())
        weak=self.exercise()
        gc.collect()  # all resources are owned by this test's main thread
        self.assertTrue(all(item() is None for item in weak))

    def exercise(self):
        with TemporaryDirectory(prefix="amadeus-caption-boundary-") as tmp:
            path=Path(tmp)/"synthetic.sqlite3"
            try:
                root=tk.Tk()
            except tk.TclError:
                self.skipTest("Tk unavailable")
            root.withdraw()  # no mapping, foregrounding, show(), or native device
            real_viewable=root.winfo_viewable
            provider=GatedOllama()
            errors=[]
            root.report_callback_exception=lambda _cls,value,_tb:errors.append(value)
            ui=session=None
            try:
                with ExitStack() as test:
                    test.enter_context(patch.object(desktop,"attach_window_layout",return_value=None))
                    test.enter_context(patch.object(desktop,"JapaneseVoice",side_effect=AssertionError("physical speech")))
                    test.enter_context(patch.object(desktop,"HoldRecorder",side_effect=AssertionError("physical input")))
                    test.enter_context(patch.object(Ollama,"_stream_reply",side_effect=AssertionError("real model")))
                    session=Session(path,provider)
                    ui=desktop.Window(root,session)
                    weak=(ref(root),ref(ui),ref(ui.captions.mode))
                    logical=SimpleNamespace(viewable=1,playing=None)
                    sent=test.enter_context(patch.object(ui.speaker,"submit",return_value=True))
                    test.enter_context(patch.object(ui.speaker,"playing_index",side_effect=lambda _ticket:logical.playing))
                    test.enter_context(patch.object(root,"winfo_viewable",side_effect=lambda:logical.viewable))

                    def wait(check):
                        end=monotonic()+4
                        while monotonic()<end:
                            root.update()
                            if errors:
                                raise errors[0]
                            self.assertFalse(real_viewable())
                            if check():
                                return
                            sleep(.005)
                        self.fail("did not reach caption checkpoint")

                    wait(lambda:not ui.busy)
                    ui.voiced.set(True)
                    ui.start("send",QUESTION)
                    wait(lambda:sent.call_count==1)
                    self.assertEqual(ui.captions.display.get(),"晨光很柔和。")

                    ui.check_focus(SimpleNamespace(widget=root))
                    ui.unmapped(SimpleNamespace(widget=ui.send_btn))
                    self.assertEqual(ui.captions.display.get(),"晨光很柔和。")
                    logical.viewable=0
                    ui.unmapped(SimpleNamespace(widget=root))
                    self.assertEqual(ui.resume.captions,{})
                    self.assertIsNone(ui.captions.timer)
                    self.assertEqual(ui.captions.display.get(),"")

                    provider.hidden_ready.set()
                    wait(lambda:sent.call_count==2)
                    self.assertIn("树影缓缓拉长。",ui.log.get("1.0","end"))
                    self.assertNotIn(2,ui.resume.captions)
                    self.assertEqual(ui.captions.display.get(),"")

                    logical.viewable,logical.playing=1,2
                    ui.sync_output_caption()
                    self.assertEqual(ui.captions.display.get(),"")
                    provider.new_ready.set()
                    wait(lambda:sent.call_count==3 and not ui.busy)
                    logical.playing=3
                    ui.sync_output_caption()
                    self.assertEqual(ui.captions.display.get(),"小路尽头也亮了。")
                    self.assertEqual(provider.calls,1)
                    with closing(sqlite3.connect(path.resolve().as_uri()+"?mode=ro",uri=True)) as db:
                        rows=db.execute("SELECT question,answer,status FROM turns").fetchall()
                    self.assertEqual(rows,[(QUESTION,"\n".join(REPLIES),"done")])
                    self.assertFalse(real_viewable())
            finally:
                provider.release()
                if ui is not None:
                    # Explicit fixture cleanup of its trace so it cannot retain
                    # the window through a later test's thread-finalized Tcl var.
                    for ops,callback in ui.captions.mode.trace_info():
                        ui.captions.mode.trace_remove(ops,callback)
                    try:
                        ui.close()
                    finally:
                        ui.speaker.close()
                        ui.speaker.on_failure=ui.speaker.notify=None
                else:
                    root.destroy()
                    if session is not None:
                        session.request("exit")
                if session is not None:
                    session.worker.join(4)
                    self.assertFalse(session.worker.is_alive())
            return weak
