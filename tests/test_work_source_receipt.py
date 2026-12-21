"""Hold real local sidebar receipts; show why a stale card cannot reopen its original."""
import gc
from time import monotonic, sleep
from datetime import datetime
import tkinter as tk
import unittest
from unittest.mock import patch

from tests import test_work_dismiss_undo as harness

SOURCE = "核对原文"


class WorkSourceReceiptTest(unittest.TestCase):
    say = harness.DesktopUndoTest.say
    idle = harness.DesktopUndoTest.idle
    widgets = harness.DesktopUndoTest.widgets
    button = harness.DesktopUndoTest.button
    click = harness.DesktopUndoTest.click
    prepare = harness.DesktopUndoTest.prepare

    def setUp(self):
        harness.DesktopUndoTest.setUp(self)
        self.forward = self.ui.handle
        self.reports = []
        self.readies = []
        self.hold = False
        def collect(kind,value):
            if self.hold and kind == "work_source":
                self.reports.append(value)
            elif self.hold and kind == "ready" and value is self.ui.stop_event:
                self.readies.append(value)
            else:
                self.forward(kind,value)
        self.ui.handle = collect

    def tearDown(self):
        self.forward = None
        harness.DesktopUndoTest.tearDown(self)
        gc.collect()

    def begin(self):
        self.reports.clear()
        self.readies.clear()
        self.hold = True
        widget = self.button(SOURCE)
        self.assertIsNotNone(widget)
        widget.invoke()
        limit = monotonic()+4
        while monotonic()<limit:
            self.root.update()
            if self.errors:
                raise self.errors[0]
            if self.reports and self.readies:
                return
            sleep(.005)
        self.fail("No local source receipt and ready marker")

    def finish_read(self):
        self.hold = False
        self.forward("ready",self.readies[-1])
        self.idle()

    def test_elapsed_display_result_cannot_reopen_source(self):
        self.now = int(datetime(2026,6,1,21,59,50).timestamp())
        tick = [monotonic()]
        with patch("amadeus.desktop.monotonic",side_effect=lambda:tick[0]), \
             patch("amadeus.session.monotonic",side_effect=lambda:tick[0]):
            self.prepare()
            self.begin()
            tick[0] += 11
            self.root.after_cancel(self.ui.work_expiry)  # Dispatch the exact UI callback deterministically.
            self.ui._expire_work_card()
            self.assertIsNone(self.ui.work_source)
            self.forward("work_source",self.reports[0])
            self.assertIsNone(self.ui.work_source)
            self.finish_read()

    def test_expired_click_and_reply_are_rejected_even_before_timer_runs(self):
        self.now = int(datetime(2026,6,1,21,59,50).timestamp())
        tick = [monotonic()]
        with patch("amadeus.desktop.monotonic",side_effect=lambda:tick[0]),              patch("amadeus.session.monotonic",side_effect=lambda:tick[0]):
            self.prepare()
            self.begin()
            tick[0] += 11
            self.assertIsNotNone(self.ui.work_expiry)
            self.forward("work_source",self.reports[0])
            self.assertIsNone(self.ui.work_source)
            self.finish_read()
            with patch.object(self.session,"request",wraps=self.session.request) as requests:
                self.button(SOURCE).invoke()
                self.assertFalse(requests.called)

    def test_old_ticket_cannot_consume_fresh_read_of_same_source(self):
        self.prepare()
        self.begin()
        stale = self.reports[0]
        self.ui.stop()
        self.finish_read()
        self.begin()
        self.forward("work_source",stale)
        self.assertIsNone(self.ui.work_source)
        self.forward("work_source",self.reports[0])
        self.assertIsNotNone(self.ui.work_source)
        report, = [w for w in self.widgets(self.ui.work_source) if isinstance(w,tk.Text)]
        text = report.get("1.0","end")
        self.assertIn("#1",text)
        self.assertIn("明天有面试",text)
        self.ui._close_work_source()
        self.finish_read()

    def test_sidebar_close_and_private_roundtrip_reject_held_reply(self):
        self.prepare()
        self.begin()
        closed = self.reports[0]
        self.ui.toggle_work()
        self.assertIsNone(self.ui.work)
        self.finish_read()
        self.ui.work_btn.invoke()  # The caption may already be 工作 · 1.
        self.idle()
        self.begin()
        self.forward("work_source",closed)
        self.assertIsNone(self.ui.work_source)
        private = self.reports[0]
        self.ui.stop()
        self.finish_read()
        self.click("进入私密")
        self.assertIsNone(self.ui.work)
        self.forward("work_source",private)
        self.assertIsNone(self.ui.work_source)
        self.click("返回普通")
        self.ui.work_btn.invoke()  # The caption may already be 工作 · 1.
        self.idle()
        self.begin()
        self.forward("work_source",private)
        self.assertIsNone(self.ui.work_source)
        self.forward("work_source",self.reports[0])
        self.assertIsNotNone(self.ui.work_source)
        self.ui._close_work_source()
        self.finish_read()
