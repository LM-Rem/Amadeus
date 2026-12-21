"""Real hidden Tk/Session with a blocking source check and a fake clipboard."""
from contextlib import closing, contextmanager
from datetime import datetime
import gc
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from time import monotonic, sleep
import tkinter as tk
import unittest
from unittest.mock import patch

from amadeus import desktop, work_brief
from amadeus.core import Chat, Store
from amadeus.extraction import ZONE
from amadeus.providers import Mock
from amadeus.session import Session


class WorkCopyCancelTest(unittest.TestCase):
    def setUp(self):
        tmp=TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path=Path(tmp.name)/"fixture.sqlite"
        self.now=int(datetime(2026,12,19,13,tzinfo=ZONE).timestamp())
        store=Store(self.path)
        with closing(store.db):
            chat=Chat(store,Mock(0),clock=lambda:self.now)
            self.assertEqual(chat.send("明天有面试",lambda _:None),"done")
            self.source,=work_brief.recent(store,"mock",self.now)
        try:
            self.root=tk.Tk()
        except tk.TclError:
            self.skipTest("Tk display unavailable")
        self.root.withdraw()
        self.errors=[]
        self.root.report_callback_exception=lambda _kind,error,_trace:self.errors.append(error)
        self.clipboard=["PREVIOUS CLIPBOARD SENTINEL"]
        self.clipboard_actions=[]
        def clear():
            self.clipboard_actions.append("clear")
            self.clipboard.clear()
        def append(text):
            self.clipboard_actions.append("append")
            self.clipboard.append(text)
        self.root.clipboard_clear=clear
        self.root.clipboard_append=append
        self.replies=[]
        with patch("amadeus.session.Chat",side_effect=lambda *a,**k:Chat(*a,clock=lambda:self.now,**k)), \
             patch.object(desktop,"attach_window_layout",return_value=None), \
             patch.object(desktop,"JapaneseVoice",side_effect=AssertionError("unexpected audio engine")), \
             patch.object(desktop,"HoldRecorder",side_effect=AssertionError("unexpected microphone")):
            self.session=Session(self.path,Mock(0))
            self.window=desktop.Window(self.root,self.session)
            handle=self.window.handle
            def dispatch(kind,value):
                if kind=="work_copy_checked":
                    self.replies.append(value)
                return handle(kind,value)
            self.window.handle=dispatch
            self.idle()
        self.window.work_btn.invoke()
        self.wait(lambda:self.button("会前简报草稿") is not None and not self.window.busy)
        self.button("会前简报草稿").invoke()
        self.wait(lambda:self.window.work.brief is not None and not self.window.busy)
        self.editor=next(w for w in self.window.work.brief.winfo_children() if isinstance(w,tk.Text))
        self.editor.insert("end","\n仅本地的合成编写内容")
        self.root.update()
        self.assertEqual(self.window.work.draft_token,self.source.token)

    def tearDown(self):
        self.window.close()
        self.window.speaker.close()
        self.session.worker.join(5)
        self.assertFalse(self.session.worker.is_alive())
        self.assertFalse(self.window.speaker.worker.is_alive())
        self.window.handle=None
        self.editor=self.window=self.root=self.session=None
        gc.collect()

    def wait(self,condition):
        t=monotonic()+5
        while monotonic()<t:
            self.root.update()
            if self.errors:
                raise self.errors[0]
            if condition():
                return
            sleep(.005)
        self.fail("Work draft callback did not reach the expected stage")

    def idle(self):
        self.wait(lambda:not self.window.busy and self.window.work_query is None)

    def widgets(self,parent):
        for child in parent.winfo_children():
            yield child
            yield from self.widgets(child)

    def button(self,text):
        return next((w for w in self.widgets(self.root) if isinstance(w,tk.Button) and w.cget("text")==text),None)

    @contextmanager
    def checked_later(self):
        entered,release=Event(),Event()
        original=work_brief.current
        def held(store,scope,now,token):
            result=original(store,scope,now,token)
            if token==self.source.token:
                entered.set()
                if not release.wait(5):
                    raise AssertionError("synthetic source confirmation blocked")
            return result
        with patch.object(work_brief,"current",side_effect=held):
            self.button("复制草稿").invoke()
            try:
                self.assertTrue(entered.wait(3))
                yield
            finally:
                release.set()
            self.wait(lambda:bool(self.replies))
        self.assertTrue(self.replies[-1][1])  # Same valid source, no failure shortcut.

    def assert_cancelled_without_clipboard_side_effects(self):
        self.assertEqual(self.clipboard,["PREVIOUS CLIPBOARD SENTINEL"])
        self.assertEqual(self.clipboard_actions,[])
        self.assertEqual(self.window.work.draft_token,self.source.token)
        self.assertIsNotNone(self.window.work.brief)

    def copy_fresh_once(self):
        current=self.editor.get("1.0","end-1c")
        first=self.replies[-1][0]
        count=len(self.replies)
        self.button("复制草稿").invoke()
        self.wait(lambda:len(self.replies)>count)
        self.assertNotEqual(self.replies[-1][0],first)
        self.assertEqual(self.clipboard,[current])
        self.assertEqual(self.clipboard_actions,["clear","append"])

    def test_esc_revokes_queued_copy_and_keeps_draft(self):
        text=self.editor.get("1.0","end-1c")
        with self.checked_later():
            self.window.stop()
        self.assert_cancelled_without_clipboard_side_effects()
        self.assertEqual(self.editor.get("1.0","end-1c"),text)
        self.copy_fresh_once()

    def test_even_reverted_edit_revokes_previous_copy(self):
        text=self.editor.get("1.0","end-1c")
        with self.checked_later():
            marker="changed then reverted"
            self.editor.insert("1.0",marker)
            self.root.update()  # Real Tk edit notification, no fake event.
            self.editor.delete("1.0",f"1.0+{len(marker)}c")
            self.root.update()
            self.assertEqual(self.editor.get("1.0","end-1c"),text)
        self.assert_cancelled_without_clipboard_side_effects()
        self.editor.insert("end","新的结束")
        self.root.update()
        self.copy_fresh_once()


    def test_old_approval_cannot_copy_or_disarm_the_new_confirmation(self):
        with self.checked_later():
            self.window.stop()
            self.editor.insert("end","\n用户再次确认的新版")
            self.root.update()
            new_text=self.editor.get("1.0","end-1c")
            self.button("复制草稿").invoke()
        self.wait(lambda:len(self.replies)==2)
        self.assertNotEqual(self.replies[0][0],self.replies[1][0])
        self.assertTrue(all(r[1] for r in self.replies))
        self.assertEqual(self.clipboard,[new_text])
        self.assertEqual(self.clipboard_actions,["clear","append"])
