"""Independent Windows Tk edges; no sound, database, browser, or model. Run as a script."""
import os
import tkinter as tk
import unittest
from queue import Queue
from threading import Event
from types import SimpleNamespace
from unittest.mock import patch

from amadeus import desktop

@unittest.skipUnless(os.name == "nt", "Windows Tk caption surface")
class CaptionEdges(unittest.TestCase):
    def setUp(self):
        self.root = tk.Tk()
        self.root.attributes("-alpha",0)
        sess = SimpleNamespace(events=Queue(),request=lambda *a,**k: Event(),
            motion=False,persona="synthetic",provider=desktop.Ollama())
        with patch.object(desktop,"attach_window_layout",return_value=None):
            self.ui = desktop.Window(self.root,sess)
        w = self.ui
        self.index = None
        self.controls = [patch.object(w.speaker,"submit",return_value=True),
            patch.object(w.speaker,"playing_index",side_effect=lambda t:self.index)]
        for control in self.controls:
            control.start()
        self.root.update()
        w.handle("ready",None)
        w.voiced.set(True)
        w.start("send","synthetic")
        self.closed=False

    def tearDown(self):
        if not self.closed:
            self.ui.close()
        self.ui.speaker.close()
        for control in self.controls:
            control.stop()

    def line(self,n):
        self.ui.handle("line",f"行{n}です。｜第{n}段。\n")

    def play(self,n):
        self.index=n
        self.ui.sync_output_caption()

    def test_long_queue_does_not_advance_or_lose_caption(self):
        w=self.ui
        for n in range(1,10):
            self.line(n)
            self.play(n)
            self.assertEqual(w.captions.display.get(),f"第{n}段。")
        self.line(10)
        self.assertEqual(w.captions.display.get(),"第9段。")
        for n in range(11,18): self.line(n)
        w.handle("speech_complete",None)
        self.assertFalse(w.resume.can_retry())
        self.assertLessEqual(len(w.resume.captions),9)
        self.play(10)
        self.assertEqual(w.captions.display.get(),"第10段。")
        self.play(17)
        self.assertEqual(w.captions.display.get(),"第17段。")
        w.stop()
        self.assertEqual(w.resume.take(),())

    def test_close_discards_even_finished_plan(self):
        w=self.ui
        self.line(1)
        w.handle("speech_complete",None)
        w.handle("ready",w.stop_event)
        w.close()
        self.closed=True
        self.assertEqual(w.resume.captions,{})
        self.assertEqual(w.resume.remaining(),())

    def test_hide_switch_unmap_mute_and_cancel(self):
        w=self.ui
        self.line(1); self.play(1)
        w.captions.choices["ja"].invoke()
        self.assertEqual(w.captions.display.get(),"行1です。")
        w.captions.choices["off"].invoke()
        self.line(2)
        w.captions.choices["zh"].invoke()
        self.play(2)
        self.assertEqual(w.captions.display.get(),"")
        self.line(3); self.play(3); self.root.withdraw(); self.root.update()
        self.assertEqual(w.resume.captions,{})
        self.root.deiconify(); self.root.update()
        self.line(4); self.play(4)
        w.voiced.set(False); w.mute()
        self.assertEqual(w.resume.captions,{})
        self.line(5)
        self.assertEqual(w.captions.display.get(),"第5段。")  # muted text-only still works
        w.stop(); self.line(6)
        self.assertEqual(w.captions.display.get(),"")
        w.handle("private",True); self.play(4)
        self.assertFalse(w.captions.display.get())

if __name__=="__main__":
    unittest.main()

