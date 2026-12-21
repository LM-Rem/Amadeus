import gc
import json
import tkinter as tk
from io import BytesIO
from threading import Event, Thread, current_thread, main_thread
from time import monotonic, sleep
import unittest
from unittest.mock import patch
from weakref import ref

from amadeus.local import GEMMA, Ollama
from amadeus.video_input import VideoPreview
from amadeus.video_panel import VideoPanel


class FixtureModel(Ollama):
    def __init__(self):
        super().__init__(GEMMA)
        self.calls = []
        self.cancelled = Event()
        self.pause = False

    def stream_with_preview(self, body, emit, preview, stop):
        self.calls.append(json.loads(body))
        assert preview is None
        if self.pause:
            if stop.wait(3):
                self.cancelled.set()
        emit("赤い画面です。｜画面是红色的。")


class PanelTest(unittest.TestCase):
    def test_explicit_once_and_private_close_cancels(self):
        self.assertIs(current_thread(), main_thread())
        tk_refs = self.exercise_panel()
        # Tk timer callbacks can create Python cycles even after destroy().
        # Collect here, after the exact fixture workers have quit and before
        # another test's worker is able to finalize this interpreter.
        gc.collect()
        self.assertEqual(tuple(obj() is None for obj in tk_refs), (True, True, True))

    def exercise_panel(self):
        from PIL import Image
        try:
            root = tk.Tk()
        except tk.TclError:
            self.skipTest("Tk display unavailable")
        root.withdraw()
        workers = []

        class Owner:
            private = False
            video_panel = None
            def close_video(self):
                old, self.video_panel = self.video_panel, None
                if old:
                    old.close()
            def video_model(self):
                return model

        model = FixtureModel()
        owner = Owner()
        owner.root = root

        def track_worker(*args, **kwargs):
            worker = Thread(*args, **kwargs)
            workers.append(worker)
            return worker

        def wait(until):
            deadline = monotonic()+5
            while not until() and monotonic() < deadline:
                root.update()
                sleep(.02)
            self.assertTrue(until())

        try:
            panel = owner.video_panel = VideoPanel(owner)
            panel.win.withdraw()
            tk_refs = ref(root), ref(panel), ref(panel.status)
            stream = BytesIO()
            Image.new("RGB", (640,408), "red").save(stream, "PNG")
            sample = VideoPreview(stream.getvalue(), (.3, 1., 1.64))
            with (patch("amadeus.video_panel.Thread", track_worker),
                  patch("amadeus.video_panel.filedialog.askopenfilename", return_value="synthetic.mp4"),
                  patch("amadeus.video_panel.read_video", return_value=sample)):
                panel.choose()
                wait(lambda: panel.preview is sample)
                self.assertEqual(model.calls, [])
                panel.form.insert(0, "What is visible?")
                panel.button.invoke()
                self.assertIsNone(panel.preview)
                wait(lambda: not panel.inferring)
                self.assertIn("画面是红色的", panel.answer.get("1.0","end"))
                panel.submit()
                self.assertEqual(len(model.calls), 1)
                messages = model.calls[0]["messages"]
                self.assertEqual(len(messages), 2)
                self.assertEqual(messages[1]["content"], "What is visible?")
                self.assertEqual(len(messages[1]["images"]), 1)
                panel.choose()
                wait(lambda: panel.preview is sample)
                panel.form.insert(0, "Which color?")
                model.pause = True
                panel.submit()
                wait(lambda: len(model.calls)==2)
                owner.private = True
                owner.close_video()
                wait(model.cancelled.is_set)
                self.assertIsNone(panel.photo)
                self.assertFalse(panel.win.winfo_exists())
        finally:
            try:
                owner.close_video()
            finally:
                try:
                    for worker in workers:
                        worker.join(4)
                    self.assertFalse(any(worker.is_alive() for worker in workers))
                finally:
                    root.destroy()
        self.assertEqual(len(workers), 4)
        return tk_refs
