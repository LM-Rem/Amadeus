"""Actual Window/Session diary results with a controlled UI dequeue boundary."""
from contextlib import closing
from datetime import datetime
import gc
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic, sleep
import tkinter as tk
import unittest
from unittest.mock import patch

from amadeus import desktop
from amadeus.core import Chat, Store
from amadeus.extraction import ZONE
from amadeus.providers import Mock
from amadeus.reflection import Draft, diary
from amadeus.session import Session


class DiaryReceiptTest(unittest.TestCase):
    def setUp(self):
        tmp=TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path=Path(tmp.name)/"fixture.sqlite"
        self.now=int(datetime(2026,12,19,15,tzinfo=ZONE).timestamp())
        store=Store(self.path)
        with closing(store.db):
            chat=Chat(store,Mock(0),clock=lambda:self.now)
            for message in ("经历「灯塔」：合成甲原文","经历「港湾」：合成乙原文"):
                self.assertEqual(chat.send(message,lambda _:None),"done")
            view=diary(store.db,"mock","kurisu-v3",self.now)
        self.day=view.day.isoformat()
        self.turns={item.label:item.turn_id for item in view.sources}
        try:
            self.root=tk.Tk()
        except tk.TclError:
            self.skipTest("Tk display unavailable")
        self.root.withdraw()
        self.errors=[]
        self.root.report_callback_exception=lambda _kind,error,_tb:self.errors.append(error)
        with patch("amadeus.session.Chat",side_effect=lambda *a,**k:Chat(*a,clock=lambda:self.now,**k)), \
             patch.object(desktop,"attach_window_layout",return_value=None), \
             patch.object(desktop,"JapaneseVoice",side_effect=AssertionError("unexpected voice")), \
             patch.object(desktop,"HoldRecorder",side_effect=AssertionError("unexpected microphone")):
            self.session=Session(self.path,Mock(0))
            self.window=desktop.Window(self.root,self.session)
            deadline=monotonic()+5
            while monotonic()<deadline:
                self.root.update()
                if self.errors:
                    raise self.errors[0]
                if not self.window.busy and self.window.work_query is None:
                    break
                sleep(.005)
            else:
                self.fail("Desktop did not become available")
        # Only change delivery timing in the fixture. The real Session still
        # produces all results from the original operation and SQLite.
        self.root.after_cancel(self.window.poll_timer)
        self.window.poll_timer=None

    def tearDown(self):
        self.window.close()
        self.window.speaker.close()
        self.session.worker.join(5)
        self.assertFalse(self.session.worker.is_alive())
        self.assertFalse(self.window.speaker.worker.is_alive())
        self.root=self.window=self.session=None
        gc.collect()

    def request(self,action,value=None):
        self.window.start(action,value)
        token=self.window.stop_event
        self.assertTrue(self.window.busy)
        batch=[]
        for _ in range(20):
            event=self.session.events.get(timeout=3)
            batch.append(event)
            if event==("ready",token):
                return batch
        self.fail("Session did not finish the diary read")

    def delivery(self,batch):
        for event in batch:
            self.window.handle(*event)

    def panes(self,title):
        return [w for w in self.root.winfo_children() if isinstance(w,tk.Toplevel) and w.title()==title]

    def test_escape_after_preview_result_is_queued_does_not_open_diary(self):
        events=self.request("diary",self.day)
        self.assertTrue(any(kind=="diary" for kind,_ in events))
        self.window.stop()
        self.delivery(events)
        self.assertFalse(self.panes("本机日记预览"))
        self.delivery(self.request("diary",self.day))
        pane,=self.panes("本机日记预览")
        report,=[w for w in pane.winfo_children() if isinstance(w,tk.Text)]
        self.assertIn("合成甲原文",report.get("1.0","end"))
        self.assertIn("合成乙原文",report.get("1.0","end"))

    def test_old_source_result_does_not_replace_fresh_selected_source(self):
        old=self.request("diary_source",(self.day,self.turns["灯塔"]))
        source,=[event for event in old if event[0]=="diary_source"]
        self.window.stop()
        self.delivery([event for event in old if event!=source])
        fresh=self.request("diary_source",(self.day,self.turns["港湾"]))
        self.window.handle(*source)
        self.assertFalse(self.panes("日记 · 核对原文"))
        self.delivery(fresh)
        pane,=self.panes("日记 · 核对原文")
        report,=[w for w in pane.winfo_children() if isinstance(w,tk.Text)]
        self.assertIn("合成乙原文",report.get("1.0","end"))
        self.assertNotIn("合成甲原文",report.get("1.0","end"))

    def test_privacy_round_trip_does_not_restore_a_stale_diary_or_delete_history(self):
        old=self.request("diary",self.day)
        preview,=[event for event in old if event[0]=="diary"]
        self.window.stop()
        self.delivery([event for event in old if event!=preview])
        self.delivery(self.request("private"))
        self.assertTrue(self.window.private)
        self.window.handle(*preview)
        self.assertFalse(self.panes("本机日记预览"))
        self.delivery(self.request("private"))
        self.assertFalse(self.window.private)
        current=self.request("diary",self.day)
        self.window.handle(*preview)
        self.assertFalse(self.panes("本机日记预览"))
        self.delivery(current)
        pane,=self.panes("本机日记预览")
        report,=[w for w in pane.winfo_children() if isinstance(w,tk.Text)]
        self.assertIn("合成甲原文",report.get("1.0","end"))
        self.delivery(self.request("private"))
        self.assertFalse(pane.winfo_exists())
        self.delivery(self.request("private"))
        self.delivery(self.request("diary",self.day))
        pane,=self.panes("本机日记预览")
        report,=[w for w in pane.winfo_children() if isinstance(w,tk.Text)]
        self.assertIn("合成甲原文",report.get("1.0","end"))

    def test_reflection_fixture_requires_its_own_live_request(self):
        def fixture(view,provider,stop):
            return Draft(view.day,"合成だけ。","仅用于验证窗口的合成反思。",view.sources)
        title="反思草稿 · "+self.day
        with patch("amadeus.session.generate",side_effect=fixture):
            cancelled=self.request("draft_reflection",self.day)
            self.assertTrue(any(kind=="reflection_draft" for kind,_ in cancelled))
            self.window.stop()
            self.delivery(cancelled)
            self.assertFalse(self.panes(title))
            self.delivery(self.request("draft_reflection",self.day))
        pane,=self.panes(title)
        report,=[w for w in pane.winfo_children() if isinstance(w,tk.Text)]
        self.assertIn("仅用于验证窗口的合成反思",report.get("1.0","end"))
        self.delivery(self.request("private"))
        self.assertFalse(pane.winfo_exists())
