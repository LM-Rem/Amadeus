"""Hidden Tk, actual Speaker/session and synthetic audio sink/ordinary SQLite."""
from contextlib import closing
import gc
from pathlib import Path
from queue import Queue
import sqlite3
from tempfile import TemporaryDirectory
from threading import Event
from time import monotonic, sleep
import tkinter as tk
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from amadeus import desktop
from amadeus.providers import Mock
from amadeus.session import Session
from amadeus.speech_resume import LocalDelivery

FIRST="最初の文。"
SECOND="次の文。"
TWO=FIRST+"｜第一句。\n"+SECOND+"｜第二句。"


class WindowDeliveryTest(unittest.TestCase):
    def setUp(self):
        tmp=TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path=Path(tmp.name)/"fixture.sqlite"
        self.errors=[]
        self.new_root()
        self.provider=Mock(0)
        self.provider.stream=lambda _request,emit:emit(TWO)
        self.gate=Event()
        self.starts,self.receipts=Queue(),Queue()
        self.new_window()

    def new_root(self):
        try:
            self.root=tk.Tk()
        except tk.TclError:
            self.skipTest("Tk display unavailable")
        self.root.withdraw()
        self.root.report_callback_exception=lambda _kind,error,_trace:self.errors.append(error)

    def new_window(self):
        with patch.object(desktop,"attach_window_layout",return_value=None), \
             patch.object(desktop,"JapaneseVoice",side_effect=AssertionError("unexpected voice")), \
             patch.object(desktop,"HoldRecorder",side_effect=AssertionError("unexpected microphone")):
            self.session=Session(self.path,self.provider)
            self.window=desktop.Window(self.root,self.session)
        self.window.speaker.factory=lambda:SimpleNamespace(rate=44100,generate=lambda text:text)
        def consume(text,rate,token):
            if rate!=44100:
                raise AssertionError("unexpected synthetic rate")
            self.starts.put((text,token))
            if text==SECOND and not self.gate.wait(5):
                raise AssertionError("synthetic sentence not released")
        self.window.speaker.sink=consume
        self.window.speaker.notify=lambda i,result:self.receipts.put((i,result))
        self.wait(lambda:not self.window.busy and self.window.work_query is None)

    def tearDown(self):
        self.gate.set()
        self.close_window()
        self.window=self.root=self.session=None
        gc.collect()

    def close_window(self):
        self.window.close()
        self.window.speaker.close()
        self.session.worker.join(5)
        self.assertFalse(self.session.worker.is_alive())
        self.assertFalse(self.window.speaker.worker.is_alive())

    def wait(self,condition):
        deadline=monotonic()+5
        while monotonic()<deadline:
            self.root.update()
            if self.errors:
                raise self.errors[0]
            if condition():
                return
            sleep(.004)
        self.fail("Software-receipt fixture did not reach expected stage")

    def rows(self):
        with closing(sqlite3.connect(self.path.resolve().as_uri()+"?mode=ro",uri=True)) as db:
            return db.execute("SELECT id, question, answer, status FROM turns ORDER BY seq").fetchall()

    def note(self):
        note=getattr(self.window,"voice_delivery_note",None)
        return note.get() if note is not None else ""

    def begin_half(self):
        self.window.voiced.set(True)
        self.window.start("send","请说两句话介绍合成纸飞机。")
        self.wait(lambda:not self.window.busy and self.starts.qsize()==2)
        first,ticket=self.starts.get_nowait()
        second,previous=self.starts.get_nowait()
        self.assertEqual((first,second),(FIRST,SECOND))
        self.assertIs(ticket,previous)
        self.assertEqual(self.receipts.get(timeout=2),(1,"drained"))
        return ticket

    def test_text_is_full_but_software_only_confirms_first_block(self):
        ticket=self.begin_half()
        original,=self.rows()
        self.assertEqual((original[2],original[3]),(TWO,"done"))
        self.assertIn("1/2",self.note())
        self.assertIn("仅软件回执",self.note())
        self.assertNotIn("已听到",self.note())
        self.assertEqual(self.window.voice_delivery.turn_id,original[0])
        self.window.stop()
        self.gate.set()
        self.wait(lambda:not self.window.speaker.output_active)
        self.assertEqual(self.rows(),[original])
        self.assertIn("1/2",self.note())
        self.assertFalse(self.window.speaker.drained_for(ticket))

        self.window.resume_speech()
        self.wait(lambda:"2/2" in self.note())
        spoken,resumed=self.starts.get_nowait()
        self.assertEqual(spoken,SECOND)
        self.assertIsNot(resumed,ticket)
        self.assertEqual(self.receipts.get(timeout=2),(2,"drained"))
        self.assertEqual(self.rows(),[original])

    def test_fresh_text_rejects_old_ticket_and_old_saved_event(self):
        previous=self.begin_half()
        original,=self.rows()
        stale=self.window.stop_event,original[0]
        self.gate.set()
        self.wait(lambda:"2/2" in self.note())
        self.window.voiced.set(False)
        self.window.start("send","下一轮仅保留文字。")
        self.assertEqual(self.note(),"")
        self.window.handle("speech_delivery",stale)
        self.wait(lambda:not self.window.busy)
        self.assertEqual(self.note(),"")
        self.assertIsNone(self.window.voice_delivery.turn_id)
        self.assertTrue(previous.is_set())
        self.assertEqual([row[2:] for row in self.rows()],[(TWO,"done"),(TWO,"done")])

    def test_private_and_reopen_keep_old_text_without_receipt(self):
        self.begin_half()
        original,=self.rows()
        self.window.start("private")
        self.assertEqual(self.note(),"")
        self.gate.set()
        self.wait(lambda:not self.window.busy and self.window.private)
        self.window.start("send","私密合成果实")
        self.wait(lambda:not self.window.busy)
        self.assertEqual(self.note(),"")
        self.window.start("private")
        self.wait(lambda:not self.window.busy and not self.window.private)
        self.assertEqual(self.note(),"")
        self.assertEqual(self.rows(),[original])
        self.close_window()
        self.window=self.root=self.session=None
        gc.collect()
        self.new_root()
        self.new_window()
        self.assertEqual(self.rows(),[original])
        self.assertEqual(self.note(),"")
        self.assertIsNone(self.window.voice_delivery.turn_id)

    def test_confirmed_local_withdrawal_clears_receipt_and_original(self):
        self.begin_half()
        with closing(sqlite3.connect(self.path.resolve().as_uri()+"?mode=ro",uri=True)) as db:
            seq,=db.execute("SELECT seq FROM turns").fetchone()
        with patch.object(desktop.messagebox,"askyesno",return_value=True) as confirm:
            # The normal preview event triggers the existing confirmation and real erase.
            self.session.request("preview",seq)
            self.wait(lambda:confirm.call_count == 1)
            self.assertEqual(self.note(),"")
            self.gate.set()
            self.wait(lambda:not self.rows() and not self.window.speaker.output_active)
        self.assertEqual(self.rows(),[])
        self.assertEqual(self.note(),"")
        self.assertIsNone(self.window.voice_delivery.turn_id)


class DeliveryReceiptTest(unittest.TestCase):
    def test_only_contiguous_current_ticket_and_explicit_exact_suffix(self):
        first,replay=Event(),Event()
        evidence=LocalDelivery()
        evidence.begin("current",first,(1,2,3))
        evidence.observe(replay,{1,2,3})
        evidence.observe(first,{2,3})
        evidence.begin("late issue",replay,(1,))
        self.assertEqual(evidence.turn_id,"current")
        self.assertEqual(evidence.prefix,0)
        evidence.seal(first,{1,3})
        self.assertEqual(evidence.prefix,1)
        evidence.observe(first,{1,2,3})
        self.assertEqual(evidence.prefix,1)
        evidence.rebind(replay,(3,))
        self.assertIsNone(evidence.ticket)
        evidence.rebind(replay,(2,3))
        evidence.observe(replay,{3})
        self.assertEqual(evidence.prefix,1)
        evidence.observe(replay,{2,3})
        self.assertEqual(evidence.prefix,3)
        evidence.clear()
        evidence.observe(replay,{2,3})
        self.assertIsNone(evidence.turn_id)
        self.assertEqual((evidence.prefix,evidence.total),(0,0))

    def test_reject_incomplete_or_out_of_bound_plan(self):
        evidence=LocalDelivery()
        evidence.begin("bad",Event(),(1,3))
        evidence.begin("bad",Event(),range(1,10))
        evidence.begin("bad",None,(1,))
        self.assertIsNone(evidence.turn_id)
