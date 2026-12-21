"""Explicit Windows image cancellation, with only synthetic pictures and a temporary SQLite."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from time import monotonic, sleep
import tkinter as tk
import unittest
from unittest.mock import patch

from amadeus import desktop
from amadeus.core import Store
from amadeus.local import GEMMA, Ollama
from amadeus.session import Session
from amadeus.timeline import Timeline
from research.personality.model_trial import panel


@unittest.skipUnless(os.name == "nt", "Windows hidden Tk and a synthetic file picker")
class PictureCancelTest(unittest.TestCase):
    def setUp(self):
        temp = Path(self.enterContext(TemporaryDirectory(prefix="p7-picture-cancel-")))
        self.path, self.db = temp / "synthetic.png", temp / "synthetic.sqlite"
        self.path.write_bytes(panel(False))
        self.root = tk.Tk()
        self.root.attributes("-alpha", 0)
        self.errors = []
        self.root.report_callback_exception = lambda _k, v, _tb: self.errors.append(v)
        self.provider = Ollama(GEMMA)
        self.stream = self.enterContext(patch.object(
            self.provider, "stream", side_effect=lambda _, emit: emit("27だよ。｜是27。")))
        self.enterContext(patch("socket.socket.connect", side_effect=AssertionError("No network in fixture")))
        self.session = Session(self.db, self.provider)
        dialog = desktop.Window.dialog

        def hidden(window, title):
            item = dialog(window, title)
            item.attributes("-alpha", 0)
            return item

        self.enterContext(patch.object(desktop.Window, "dialog", hidden))
        with patch.object(desktop, "attach_window_layout", return_value=None):
            self.window = desktop.Window(self.root, self.session)
        self.addCleanup(self.close)
        self.until(lambda: not self.window.busy)

    def close(self):
        self.window.close()
        self.window.speaker.close()
        self.session.worker.join(4)

    def until(self, predicate):
        deadline = monotonic() + 5
        while monotonic() < deadline:
            self.root.update()
            if self.errors:
                raise self.errors.pop(0)
            if predicate():
                return
            sleep(.003)
        self.fail("Expected Windows state was not reached")

    def dialogs(self, prefix):
        return [w for w in self.root.winfo_children()
                if isinstance(w, tk.Toplevel) and w.title().startswith(prefix)]

    def select(self, callback):
        with patch.object(desktop.filedialog, "askopenfilename", side_effect=callback):
            self.window.picture_btn.invoke()
        self.root.update()

    def insert_picture(self):
        self.select(lambda **_: str(self.path))
        preview, = self.dialogs("分享一张图片")
        button = next(w for w in preview.winfo_children()
                      if isinstance(w, tk.Button) and w["text"] == "发送图片并保存问答")
        self.stream.assert_not_called()
        button.invoke()
        self.until(lambda: not self.window.busy)
        self.stream.assert_called_once()
        store = Store(self.db)
        try:
            record, = store.timeline.find("ollama", "图片")
            return record.seq
        finally:
            store.db.close()

    def test_file_picker_returns_after_esc_without_reopening_preview(self):
        self.window.entry.insert(0, "合成主输入草稿")

        def picker(**_):
            self.window.stop()
            return str(self.path)

        with patch.object(desktop, "load_preview", wraps=desktop.load_preview) as load:
            self.select(picker)
            self.assertFalse(self.dialogs("分享一张图片"))
            load.assert_not_called()
        self.assertEqual(self.window.entry.get(), "合成主输入草稿")
        self.stream.assert_not_called()
        self.select(lambda **_: str(self.path))
        self.assertEqual(len(self.dialogs("分享一张图片")), 1)

    def test_file_picker_returns_after_private_roundtrip_without_reading_old_file(self):
        def picker(**_):
            self.window.privacy.invoke()
            self.until(lambda: not self.window.busy and self.window.private)
            self.window.privacy.invoke()
            self.until(lambda: not self.window.busy and not self.window.private)
            return str(self.path)

        with patch.object(desktop, "load_preview", wraps=desktop.load_preview) as load:
            self.select(picker)
            self.assertFalse(self.dialogs("分享一张图片"))
            load.assert_not_called()
        self.stream.assert_not_called()

    def test_open_preview_is_revoked_by_stop_or_private_without_consuming_draft(self):
        def find_stop(parent):
            for child in parent.winfo_children():
                if isinstance(child, tk.Button) and child["text"] == "停止  Esc":
                    return child
                found = find_stop(child)
                if found is not None:
                    return found
            return None

        self.window.entry.insert(0, "保留合成草稿")
        self.select(lambda **_: str(self.path))
        before, = self.dialogs("分享一张图片")
        find_stop(self.root).invoke()
        self.assertFalse(before.winfo_exists())
        self.assertEqual(self.window.entry.get(), "保留合成草稿")
        self.select(lambda **_: str(self.path))
        pending, = self.dialogs("分享一张图片")
        self.window.privacy.invoke()
        self.until(lambda: not self.window.busy and self.window.private)
        self.assertFalse(pending.winfo_exists())
        self.stream.assert_not_called()

    def test_late_history_after_esc_and_fresh_explicit_read(self):
        seq = self.insert_picture()
        reached, release = Event(), Event()
        original = Timeline.picture

        def paused(timeline, scope, requested):
            data = original(timeline, scope, requested)
            reached.set()
            if not release.wait(4):
                raise AssertionError("Picture fixture was not released")
            return data

        late = []
        put = self.session.events.put

        def mirrored(item):
            if item[0] == "picture_data":
                late.append(item)
            put(item)

        with patch.object(Timeline, "picture", paused), patch.object(self.session.events, "put", mirrored):
            self.window.start("view_picture", seq)
            try:
                self.assertTrue(reached.wait(2))
                self.window.stop()
            finally:
                release.set()
            self.until(lambda: not self.window.busy)
        self.assertFalse(self.dialogs("图片副本"))
        item, = late
        self.window.start("view_picture", seq)
        self.window.handle(*item)  # Deliberately replay the old frame during a fresh read.
        self.assertFalse(self.dialogs("图片副本"))
        self.until(lambda: not self.window.busy)
        current, = self.dialogs("图片副本")
        self.assertIn(f"#{seq}", current.title())
        self.window.privacy.invoke()
        self.until(lambda: not self.window.busy and self.window.private)
        self.assertFalse(self.dialogs("图片副本"))
        self.window.handle(*item)  # A late replay cannot reopen an ordinary source in private mode.
        self.assertFalse(self.dialogs("图片副本"))
        self.stream.assert_called_once()


if __name__ == "__main__":
    unittest.main()

