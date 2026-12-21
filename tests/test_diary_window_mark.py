"""Actual diary window confirmation, ordinary SQLite, delayed synthetic UI delivery."""
from contextlib import closing
from datetime import datetime
import tkinter as tk
from tkinter import ttk
import unittest

from amadeus.core import Chat, Store
from amadeus.extraction import ZONE, day_at
from amadeus.providers import Mock
from amadeus.reflection import DiaryMark, diary, eligible_mark_sources, resolve_mark
from tests import test_diary_receipts as harness

FIRST = "黄昏画板"
SECOND = "星云纸船"


def stamps(day):
    return tuple(int(datetime(day.year,day.month,day.day,hour,tzinfo=ZONE).timestamp())
                 for hour in range(24))


def awake_on(day):
    return next(s for s in reversed(stamps(day)) if 8 <= datetime.fromtimestamp(s).hour < 22)


def put_commitments(chat, names):
    for label in names:
        assert chat.send(f"问承诺「{label}」：需要先检查哪一点？",lambda _:None) == "done"


class MarkResolutionTest(unittest.TestCase):
    def setUp(self):
        self.store = Store(":memory:")
        self.addCleanup(self.store.db.close)
        self.now = awake_on(datetime(2026,12,19,tzinfo=ZONE).date())
        self.chat = Chat(self.store,Mock(0),clock=lambda:self.synced_now)
        self.synced_now = self.now
        self.scope,self.version = "mock","kurisu-v3"
        put_commitments(self.chat,(FIRST,SECOND))
        self.day = day_at(self.now).isoformat()
        result = diary(self.store.db,self.scope,self.version,self.now)
        self.sources = {s.label:s for s in eligible_mark_sources(result)}
        self.first = (self.day,self.sources[FIRST].turn_id)

    def resolve(self, selection=None, *, version=None, now=None):
        return resolve_mark(self.store,self.scope,version or self.version,
                            self.synced_now if now is None else now,selection or self.first)

    def test_exact_persona_date_source_and_quiet_window(self):
        key,source = self.resolve()
        self.assertEqual(source,self.sources[FIRST])
        self.assertIsInstance(key,DiaryMark)
        self.assertIsNone(self.resolve(key,version="kurisu-v5"))
        self.assertIsNone(self.resolve((self.day,"unknown")))
        self.assertIsNone(self.resolve(key,now=self.now+86400))
        quiet = next((s for s in stamps(day_at(self.now)) if s>=self.now and
                      not 8<=datetime.fromtimestamp(s).hour<22),None)
        if quiet is not None:
            self.assertEqual(day_at(quiet).isoformat(),self.day)
            self.assertIsNone(self.resolve(key,now=quiet))

    def test_pause_resume_and_withdrawal_do_not_reinstate_old_proposal(self):
        key,_ = self.resolve()
        put_commitments(self.chat,("另一个标签",))
        for instruction in (f"别再问{FIRST}",f"可以继续问{FIRST}",f"我撤回关于{FIRST}的说法"):
            self.assertEqual(self.chat.send(instruction,lambda _:None),"done")
            self.assertIsNone(self.resolve(key))
        self.assertIsNotNone(self.resolve((self.day,self.sources[SECOND].turn_id)))

    def test_muted_and_erased_are_ineligible(self):
        key,source = self.resolve()
        self.store.memory.put(self.scope,FIRST,"合成记忆来源",self.now)
        self.store.memory.mute(self.scope,FIRST,True)
        self.assertIsNone(self.resolve(key))
        self.store.memory.mute(self.scope,FIRST,False)
        plan = self.store.timeline.preview(self.scope,source.seq)
        self.store.timeline.erase(self.scope,plan)
        self.assertIsNone(self.resolve(key))


class MarkWindowTest(unittest.TestCase):
    setUp = harness.DiaryReceiptTest.setUp
    tearDown = harness.DiaryReceiptTest.tearDown
    delivery = harness.DiaryReceiptTest.delivery
    request = harness.DiaryReceiptTest.request
    panes = harness.DiaryReceiptTest.panes

    def collect(self):
        token = self.window.stop_event
        self.assertTrue(self.window.busy)
        events = []
        for _ in range(25):
            event = self.session.events.get(timeout=3)
            events.append(event)
            if event == ("ready",token):
                return events
        self.fail("No ready for diary operation")

    def child(self, pane, kind, label=None):
        opened = list(pane.winfo_children())
        while opened:
            widget = opened.pop(0)
            if isinstance(widget,kind) and (label is None or str(widget.cget("text")) == label):
                return widget
            opened.extend(widget.winfo_children())
        self.fail(f"Missing {kind}: {label}")

    def click(self,pane,label):
        btn = self.child(pane,tk.Button,label)
        self.assertNotEqual(str(btn.cget("state")),"disabled")
        btn.invoke()

    def report(self,pane):
        return self.child(pane,tk.Text).get("1.0","end")

    def start_diary(self,label):
        self.now = awake_on(day_at(self.now))
        for name in (FIRST,SECOND):
            self.delivery(self.request("send",f"问承诺「{name}」：需要先检查哪一点？"))
        self.delivery(self.request("diary",self.day))
        pane, = self.panes("本机日记预览")
        choice = self.child(pane,ttk.Combobox)
        current = next(i for i,value in enumerate(choice["values"]) if label in value)
        choice.current(current)
        # Dispatch selection even though the app sits in a hidden test Tk.
        choice.event_generate("<<ComboboxSelected>>")
        self.root.update()
        return pane

    def read_rows(self):
        import sqlite3
        with closing(sqlite3.connect(self.path.resolve().as_uri()+"?mode=ro",uri=True)) as db:
            return db.execute("SELECT id,status,question,answer FROM turns ORDER BY seq").fetchall()

    def test_preview_confirm_review_same_source_and_undo(self):
        win = self.start_diary(FIRST)
        rows = self.read_rows()
        self.click(win,"预览本窗标记")
        self.assertIsNone(self.window.diary_mark)
        self.delivery(self.collect())
        preview, = self.panes("日记 · 本窗标记预览")
        self.assertIn(FIRST,self.report(preview))
        self.assertNotIn(SECOND,self.report(preview))
        self.assertIn("未创建任务、未安排提醒",self.report(preview))
        self.click(preview,"确认本窗标记")
        self.assertIsNone(self.window.diary_mark)
        self.delivery(self.collect())
        marked, = self.panes("日记 · 本窗标记")
        key = self.window.diary_mark
        self.assertEqual(key.turn_id,next(r[0] for r in rows if FIRST in r[2]))
        self.assertEqual(self.read_rows(),rows)
        self.click(marked,"返回日记")
        self.delivery(self.collect())
        diary_window, = self.panes("本机日记预览")
        self.click(diary_window,"核对本窗标记")
        self.delivery(self.collect())
        marked, = self.panes("日记 · 本窗标记")
        self.assertIn(FIRST,self.report(marked))
        self.click(marked,"撤销本窗标记")
        self.delivery(self.collect())
        self.assertIsNone(self.window.diary_mark)
        self.assertEqual(self.read_rows(),rows)

    def test_close_preview_then_late_confirm_cannot_apply_and_private_clears(self):
        pane = self.start_diary(FIRST)
        self.click(pane,"预览本窗标记")
        self.delivery(self.collect())
        preview, = self.panes("日记 · 本窗标记预览")
        self.click(preview,"确认本窗标记")
        stale = self.collect()
        self.assertTrue(any(kind=="diary_mark" for kind,_ in stale))
        preview.destroy()
        self.delivery(stale)
        self.assertIsNone(self.window.diary_mark)
        self.assertFalse(self.panes("日记 · 本窗标记"))
        pane = self.start_diary(SECOND)
        self.click(pane,"预览本窗标记")
        self.delivery(self.collect())
        preview, = self.panes("日记 · 本窗标记预览")
        self.click(preview,"确认本窗标记")
        self.delivery(self.collect())
        rows = self.read_rows()
        self.assertIsNotNone(self.window.diary_mark)
        for _ in range(2):
            self.delivery(self.request("private"))
            self.assertIsNone(self.window.diary_mark)
            self.assertFalse(self.panes("日记 · 本窗标记"))
        self.assertEqual(self.read_rows(),rows)

    def test_expired_confirmation_does_not_mark(self):
        pane = self.start_diary(FIRST)
        self.click(pane,"预览本窗标记")
        self.delivery(self.collect())
        preview, = self.panes("日记 · 本窗标记预览")
        self.click(preview,"确认本窗标记")
        batch = self.collect()
        for kind,value in batch:
            if kind == "diary_mark":
                token,(intent,proof,_) = value
                self.assertIsNotNone(proof)
                value = token,(intent,proof,float("-inf"))
            self.window.handle(kind,value)
        self.assertIsNone(self.window.diary_mark)
        self.assertFalse(self.panes("日记 · 本窗标记"))
