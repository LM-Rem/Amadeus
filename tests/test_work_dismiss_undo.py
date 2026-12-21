"""Real store, work sidebar, and session; synthetic records, no providers or devices."""
from contextlib import closing
from dataclasses import replace
from datetime import datetime
import gc
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from time import monotonic, sleep
import tkinter as tk
import unittest
from unittest.mock import patch

from amadeus import desktop, work_inbox as work
from amadeus.core import Chat, Refused, Store
from amadeus.providers import Mock
from amadeus.session import Session


class StoreUndoTest(unittest.TestCase):
    def setUp(self):
        fs = TemporaryDirectory()
        self.addCleanup(fs.cleanup)
        self.path = Path(fs.name)/"fixture.sqlite3"
        self.store = Store(self.path)
        self.addCleanup(self.store.db.close)
        self.start = int(datetime(2026, 6, 1, 12).timestamp())
        self.now = self.start+3700
        work.set_enabled(self.store,"mock",True)

    def say(self, text, stamp=None):
        chat = Chat(self.store, Mock(0), clock=lambda: self.start if stamp is None else stamp)
        self.assertEqual(chat.send(text, lambda _:None), "done")

    def ignore(self, now=None):
        now = self.now if now is None else now
        view = work.inspect(self.store,"mock",now)
        self.assertTrue(view.has_item)
        receipt = work.dismiss_receipt(self.store,"mock",now,view.token)
        self.assertIsInstance(receipt,work.Dismissal)
        self.assertFalse(work.inspect(self.store,"mock",now).has_item)
        return view, receipt

    def test_safe_agenda_and_no_repeat(self):
        self.say("明天有面试")
        before = self.store.db.execute("SELECT count(*) FROM turns").fetchone()
        old, receipt = self.ignore()
        self.assertEqual(receipt.sequences,(old.agenda.seq,))
        self.assertTrue(work.undo_dismiss(self.store,"mock",self.now,receipt))
        self.assertEqual(work.inspect(self.store,"mock",self.now).token,old.token)
        self.assertFalse(work.undo_dismiss(self.store,"mock",self.now,receipt))
        self.assertEqual(self.store.db.execute("SELECT count(*) FROM turns").fetchone(),before)

    def test_followup_sources_are_restored_without_copy(self):
        self.say("我准备整理一本旅行相册")
        self.say("封面选图还没定")
        old, receipt = self.ignore()
        self.assertEqual(receipt.sequences,(1,2))
        self.assertFalse(work.undo_dismiss(self.store,"ollama",self.now,receipt))
        self.assertTrue(work.undo_dismiss(self.store,"mock",self.now,receipt))
        self.assertEqual(work.inspect(self.store,"mock",self.now).source_ids,old.source_ids)

    def test_changed_revision_cannot_be_restored(self):
        self.say("明天有面试")
        old, receipt = self.ignore()
        self.say("面试改到今天")
        new = work.inspect(self.store,"mock",self.now)
        self.assertNotEqual(new.token, old.token)
        self.assertFalse(work.undo_dismiss(self.store,"mock",self.now,receipt))
        self.assertEqual(work.inspect(self.store,"mock",self.now).token,new.token)
        self.assertTrue(work._agenda_dismissed(self.store.db,"mock",old.agenda))

    def test_deleted_evidence_not_restored(self):
        self.say("明天有面试")
        old, receipt = self.ignore()
        self.store.memory.forget("mock","面试")
        self.assertFalse(work.undo_dismiss(self.store,"mock",self.now,receipt))
        self.assertFalse(work.inspect(self.store,"mock",self.now).has_item)

    def test_quiet_expiry_and_private_do_not_clear_ignore(self):
        self.say("明天有面试")
        now = int(datetime(2026,6,1,21,55).timestamp())
        old, receipt = self.ignore(now)
        self.assertFalse(work.undo_dismiss(self.store,"mock",now+301,receipt))
        self.assertTrue(work._agenda_dismissed(self.store.db,"mock",old.agenda))
        with self.assertRaises(Refused):
            work.undo_dismiss(self.store,"mock",now,receipt,private=True)

    def test_earlier_day_cannot_restore_even_with_a_wider_expiry(self):
        self.say("明天有面试")
        old, receipt = self.ignore()
        tomorrow = self.now + 86400
        wider = replace(receipt,until=tomorrow+600)
        self.assertFalse(work.undo_dismiss(self.store,"mock",tomorrow,wider))
        self.assertTrue(work._agenda_dismissed(self.store.db,"mock",old.agenda))

    def test_cancel_during_revalidation_rolls_back_ignore_deletion(self):
        self.say("明天有面试")
        old, receipt = self.ignore()
        stop = Event()
        inspect = work.inspect
        def cancel_after_check(*args):
            result = inspect(*args)
            self.assertEqual(result.token,old.token)
            stop.set()
            return result
        with patch.object(work,"inspect",side_effect=cancel_after_check):
            self.assertFalse(work.undo_dismiss(self.store,"mock",self.now,receipt,cancelled=stop))
        self.assertTrue(work._agenda_dismissed(self.store.db,"mock",old.agenda))
        self.assertFalse(inspect(self.store,"mock",self.now).has_item)

    def test_paused_or_disabled_no_restore(self):
        self.say("明天有面试")
        old, receipt = self.ignore()
        self.say("别再问面试了",self.now)
        self.assertFalse(work.undo_dismiss(self.store,"mock",self.now,receipt))
        self.assertTrue(work._agenda_dismissed(self.store.db,"mock",old.agenda))
        work.set_enabled(self.store,"mock",False)
        self.assertFalse(work.undo_dismiss(self.store,"mock",self.now,receipt))
        self.assertTrue(work._agenda_dismissed(self.store.db,"mock",old.agenda))


UNDO = "撤销本次忽略"
IGNORE = "忽略这条"


class DesktopUndoTest(unittest.TestCase):
    def setUp(self):
        fs = TemporaryDirectory()
        self.addCleanup(fs.cleanup)
        self.root = tk.Tk()
        self.root.withdraw()  # Real Tk widgets, no visible takeover.
        self.path = Path(fs.name)/"fixture.sqlite3"
        self.start = int(datetime(2026,6,1,12).timestamp())
        self.now = self.start
        store = Store(self.path)
        with closing(store.db):
            self.say(store,"明天有面试")
        self.now += 3700
        self.stamps = []
        self.errors = []
        self.root.report_callback_exception = lambda _typ,ex,_tb:self.errors.append(ex)
        with patch("amadeus.session.Chat",side_effect=lambda *a,**kw:Chat(*a,clock=lambda:self.now,**kw)), \
             patch.object(desktop,"attach_window_layout",return_value=None), \
             patch.object(desktop,"HoldRecorder",side_effect=AssertionError("unexpected microphone")), \
             patch.object(desktop,"JapaneseVoice",side_effect=AssertionError("unexpected audio engine")):
            self.session = Session(self.path,Mock(0))
            self.ui = desktop.Window(self.root,self.session)
            original = self.ui.handle
            def handle(kind,value):
                if kind == "work_dismissed":
                    self.stamps.append(value)
                return original(kind,value)
            self.ui.handle = handle
            self.idle()

    def tearDown(self):
        self.ui.close()
        self.session.worker.join(3)
        self.ui.speaker.close()
        self.assertFalse(self.session.worker.is_alive())
        self.assertFalse(self.ui.speaker.worker.is_alive())
        self.ui.handle = None
        self.ui = self.root = self.session = None
        gc.collect()

    def say(self, store, text):
        self.assertEqual(Chat(store,Mock(0),clock=lambda:self.now).send(text,lambda _:None),"done")

    def idle(self):
        deadline = monotonic()+4
        while monotonic()<deadline:
            self.root.update()
            if self.errors:
                raise self.errors[0]
            if not self.ui.busy and self.ui.work_query is None:
                return
            sleep(.005)
        self.fail("Work sidebar not idle: "+self.ui.status.get())

    def widgets(self, base):
        for child in base.winfo_children():
            yield child
            yield from self.widgets(child)

    def button(self, text):
        matches = [w for w in self.widgets(self.root) if isinstance(w,tk.Button) and w.cget("text")==text]
        return matches[0] if matches else None

    def click(self, text):
        widget = self.button(text)
        self.assertIsNotNone(widget,text)
        widget.invoke()
        self.idle()

    def prepare(self):
        self.click("工作")
        self.assertIsNone(self.button(IGNORE))
        self.click("开启本机建议")
        self.assertIsNotNone(self.button(IGNORE))

    def ignore(self):
        self.click(IGNORE)
        self.assertIsNone(self.button(IGNORE))
        self.assertIsNotNone(self.button(UNDO))
        self.assertTrue(any(isinstance(w,tk.Label) and w.cget("text")=="已忽略 · 原文 #1"
                            for w in self.ui.work.undo_area.winfo_children()))
        return self.stamps[-1][1]

    def test_last_ignored_card_hides_at_quiet_boundary_without_session_request(self):
        # Show an eligible card ten virtual seconds before quiet hours.
        self.now = int(datetime(2026,6,1,21,59,50).timestamp())
        self.prepare()
        frame = self.ui.work.frame
        tick = [float(int(monotonic()))]
        with patch("amadeus.session.monotonic",side_effect=lambda:tick[0]), \
             patch("amadeus.work_sidebar.monotonic",side_effect=lambda:tick[0],create=True), \
             patch.object(frame,"after",return_value="work-expiry-test") as after:
            token = self.ignore()
            self.assertEqual(self.ui.work_btn.cget("text"),"工作")
            self.assertIsNone(self.ui.work_expiry)  # No remaining suggestion timer.
            self.now += 10
            tick[0] += 10
            with patch.object(self.session,"request",wraps=self.session.request) as requested:
                if after.called:
                    milliseconds, expire = after.call_args.args
                    self.assertEqual(milliseconds,10000)
                    expire()
                self.assertIsNone(self.button(UNDO))
                self.assertEqual(self.ui.work.undo_area.winfo_children(),[])
                self.assertIsNone(self.button(IGNORE))
                requested.assert_not_called()
            # A later queued delivery of that same expired result also stays hidden.
            self.ui.work.show_dismiss_undo(*self.stamps[-1][1:])
            self.assertIsNone(self.button(UNDO))
        # A stale direct action is still rejected by the session transaction.
        self.ui.start("work_undo_dismiss",token)
        self.idle()
        self.assertEqual(self.ui.status.get(),"原建议已变化或不再可展示，未恢复。")
        self.now += 12 * 3600
        self.click("刷新建议")
        self.assertIsNone(self.button(IGNORE))  # The ignore still persisted.


    def test_replaced_expiry_and_late_click_cannot_act_on_current_control(self):
        self.prepare()
        work = self.ui.work
        tick = [100.0]
        with patch("amadeus.work_sidebar.monotonic",side_effect=lambda:tick[0]), \
             patch.object(work.frame,"after",side_effect=("old-job","new-job")) as after, \
             patch.object(work.frame,"after_cancel") as cancel, \
             patch.object(self.session,"request",wraps=self.session.request) as requested:
            work.show_dismiss_undo(object(),(1,),109)
            old_expire = after.call_args.args[1]
            work.show_dismiss_undo(object(),(2,),112)
            cancel.assert_called_once_with("old-job")
            old_expire()
            self.assertIsNotNone(self.button(UNDO))
            self.assertTrue(any(isinstance(w,tk.Label) and w.cget("text")=="已忽略 · 原文 #2"
                                for w in work.undo_area.winfo_children()))
            # If the Tk loop has not run the expiry yet, the button itself
            # still refuses to enqueue the request at the precise deadline.
            tick[0] = 112.0
            self.button(UNDO).invoke()
            self.assertIsNone(self.button(UNDO))
            self.assertEqual(cancel.call_args.args,("new-job",))
            requested.assert_not_called()


    def test_original_ui_same_source_undo_and_no_replay(self):
        self.prepare()
        token = self.ignore()
        self.click(UNDO)
        self.assertEqual(self.ui.status.get(),"已撤销本次忽略。")
        self.assertIsNone(self.button(UNDO))
        self.click("核对原文")
        self.assertTrue(any(isinstance(w,tk.Text) and "明天有面试" in w.get("1.0","end")
                            for w in self.widgets(self.ui.work_source)))
        self.ui.work_source.destroy()
        fresh = self.ignore()
        self.assertIsNot(fresh,token)
        self.ui.start("work_undo_dismiss",token)
        self.idle()
        self.assertEqual(self.ui.status.get(),"撤销已失效，请刷新建议。")
        self.assertIsNone(self.button(IGNORE))
        self.assertIsNone(self.button(UNDO))

    def test_side_close_and_private_expire_the_real_button(self):
        self.prepare()
        token = self.ignore()
        self.click("工作")
        self.assertIsNone(self.button(UNDO))
        self.click("工作")
        self.assertIsNone(self.button(UNDO))
        self.ui.start("work_undo_dismiss",token)
        self.idle()
        self.assertEqual(self.ui.status.get(),"撤销已失效，请刷新建议。")
        self.assertIsNone(self.button(IGNORE))
        self.click("进入私密")
        self.assertIsNone(self.ui.work)
        self.assertIsNone(self.button(UNDO))
        self.click("返回普通")
        self.click("工作")
        self.assertIsNone(self.button(UNDO))
        self.assertIsNone(self.button(IGNORE))

    def test_late_real_ui_request_rechecks_out_of_band_withdrawal(self):
        self.prepare()
        self.ignore()
        store = Store(self.path)
        with closing(store.db):
            store.memory.forget("mock","面试")
        self.click(UNDO)
        self.assertEqual(self.ui.status.get(),"原建议已变化或不再可展示，未恢复。")
        self.assertIsNone(self.button(IGNORE))
        self.assertIsNone(self.button(UNDO))


    def test_esc_drops_live_button_and_replayed_event(self):
        self.prepare()
        permit = self.ignore()
        reply = self.stamps[-1]
        self.ui.stop()
        self.ui.handle("work_dismissed",reply)
        self.assertIsNone(self.button(UNDO))
        self.ui.start("work_undo_dismiss",permit)
        self.idle()
        self.assertEqual(self.ui.status.get(),"撤销已失效，请刷新建议。")
        self.assertIsNone(self.button(IGNORE))

    def test_private_round_trip_drops_live_permit_and_stale_reply(self):
        self.prepare()
        permit = self.ignore()
        reply = self.stamps[-1]
        self.click("进入私密")
        self.ui.handle("work_dismissed",reply)
        self.assertIsNone(self.ui.work)
        self.click("返回普通")
        self.click("工作")
        self.ui.handle("work_dismissed",reply)
        self.assertIsNone(self.button(UNDO))
        self.ui.start("work_undo_dismiss",permit)
        self.idle()
        self.assertEqual(self.ui.status.get(),"撤销已失效，请刷新建议。")
        self.assertIsNone(self.button(IGNORE))
