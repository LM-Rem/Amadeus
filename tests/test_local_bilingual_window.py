"""Exercise the real bilingual adapter, session, and hidden Tk without sockets or audio."""
from contextlib import closing
import gc
import json
from pathlib import Path
from queue import Queue
import sqlite3
from tempfile import TemporaryDirectory
from threading import Event
from time import monotonic, sleep
import tkinter as tk
import unittest
from unittest.mock import MagicMock, Mock, patch

from amadeus import desktop
from amadeus.local import GEMMA, Ollama, PAIR_SCHEMA
from amadeus.session import Session

QUESTION = "合成样例里，杯垫与圆盘相比哪里不同？"
DRAFT = "这是刚输入的合成草稿，先不发送。"
STOPPED = "本机模型回复未通过中日双语检查，未开始朗读。"
REJECTED = {"ja":"UNRELEASED_SENTINEL", "zh":"不能公开这句。"}
ACCEPTED = {"ja":"この二つは厚みが違うよ。", "zh":"这两样东西的厚度不同。"}


class LocalBilingualWindowTest(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError:
            self.skipTest("Tk display unavailable")
        self.root.withdraw()
        self.errors, self.events, self.requests = [], [], []
        self.root.report_callback_exception = lambda _kind, exc, _trace: self.errors.append(exc)
        self.responses = Queue()
        self.blocked, self.release = Event(), Event()
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "fixture.sqlite3"
        self.transport = patch("amadeus.local.http.client.HTTPConnection", side_effect=self.connection)
        self.transport.start()
        self.addCleanup(self.transport.stop)
        self.voice = Mock(side_effect=AssertionError("no synthesis should start"))
        self.microphone = Mock(side_effect=AssertionError("no microphone should start"))
        self.output = Mock(side_effect=AssertionError("no sound device should start"))
        with patch.object(desktop,"attach_window_layout",return_value=None), \
             patch.object(desktop,"HoldRecorder",self.microphone):
            self.session = Session(self.path,Ollama(GEMMA),asr_root=None)
            self.window = desktop.Window(self.root,self.session)
        self.window.voiced.set(True)
        self.window.speaker.factory = self.voice
        self.window.speaker.sink = self.output
        self.submit = Mock(wraps=self.window.speaker.submit)
        self.window.speaker.submit = self.submit
        self.handle = self.window.handle
        self.hold = None
        def capture(kind,value):
            self.events.append((kind,value))
            if self.hold is not None and self.hold(kind,value):
                return
            self.handle(kind,value)
        self.window.handle = capture
        self.wait(lambda:not self.window.busy)

    def tearDown(self):
        self.release.set()
        self.window.close()
        self.window.speaker.close()
        self.session.worker.join(4)
        self.assertFalse(self.session.worker.is_alive())
        self.assertFalse(self.window.speaker.worker.is_alive())
        self.window.handle = self.handle
        self.handle = self.window = self.root = self.session = None
        gc.collect()

    def connection(self, host, port, timeout):
        self.assertEqual((host,port),("127.0.0.1",11434))
        reply, block = self.responses.get_nowait()
        connection = Mock()
        connection.sock = None  # Exercise parsing without ever constructing a socket.
        encoded = json.dumps({"message":{"content":json.dumps(reply,ensure_ascii=False)},
                              "done":True,"done_reason":"stop"},ensure_ascii=False).encode() + b"\n"
        def post(verb,route,body,headers):
            self.assertEqual((verb,route,headers),("POST","/api/chat",{"Content-Type":"application/json"}))
            request = json.loads(body)
            self.assertEqual((request["model"],request["format"]),(GEMMA,PAIR_SCHEMA))
            self.requests.append(request)
        def packets():
            if block:
                self.blocked.set()
                if not self.release.wait(4):
                    raise RuntimeError("fixture body was not released")
            yield encoded
        connection.request.side_effect = post
        connection.getresponse.return_value = MagicMock(status=200)
        connection.getresponse.return_value.__iter__.side_effect = packets
        return connection

    def wait(self, done):
        until = monotonic()+5
        while monotonic()<until:
            self.root.update()
            if self.errors:
                raise self.errors[0]
            if done():
                return
            sleep(.004)
        self.fail("fixture did not reach expected state")

    def send(self):
        self.window.entry.insert(0,QUESTION)
        self.window.send_btn.invoke()
        self.assertTrue(self.window.busy)
        return self.window.stop_event

    def transcript(self):
        return self.window.log.get("1.0","end")

    def rows(self):
        with closing(sqlite3.connect(self.path.resolve().as_uri()+"?mode=ro",uri=True)) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM impulses").fetchone()[0],0)
            return db.execute("SELECT question,answer,status FROM turns ORDER BY seq").fetchall()

    def assert_no_audio_or_rejected_text(self):
        self.voice.assert_not_called()
        self.output.assert_not_called()
        self.submit.assert_not_called()
        self.microphone.assert_not_called()
        self.assertNotIn(REJECTED["ja"],self.transcript())
        self.assertNotIn(REJECTED["zh"],self.transcript())
        self.assertIsNone(self.window.voice_delivery.turn_id)
        self.assertFalse(self.window.resume.can_retry())

    def test_bad_answer_recovers_draft_and_only_manual_send_retries(self):
        self.responses.put((REJECTED,False))
        self.responses.put((ACCEPTED,False))
        stop = self.send()
        self.wait(lambda:not self.window.busy)
        self.assertIn(("local_bilingual_rejected",stop),self.events)
        self.assertEqual(self.window.entry.get(),QUESTION)
        self.assertIn(STOPPED,self.window.status.get())
        self.assertIn("原问题已放回",self.window.status.get())
        self.assertNotIn("本机就绪",self.window.status.get())
        self.assertEqual(len(self.requests),1)
        self.assertEqual(self.rows(),[(QUESTION,"","failed")])
        self.assert_no_audio_or_rejected_text()
        self.assertFalse(any(kind in ("line","speech_complete","speech_delivery","saved") for kind,_ in self.events))
        self.window.voiced.set(False)
        self.window.send_btn.invoke()
        self.wait(lambda:not self.window.busy)
        self.assertEqual(len(self.requests),2)
        self.assertEqual(self.window.entry.get(),"")
        self.assertEqual(self.rows(),[(QUESTION,"","failed"),
                                     (QUESTION,ACCEPTED["ja"]+"｜"+ACCEPTED["zh"],"done")])
        self.assertNotIn(STOPPED,self.window.status.get())

    def test_new_draft_and_explicitly_cleared_new_edit_are_not_overwritten(self):
        for remaining in (DRAFT,""):
            with self.subTest(remaining=remaining):
                self.responses.put((REJECTED,False))
                self.send()
                self.window.entry.insert(0,DRAFT)
                if not remaining:
                    self.window.entry.delete(0,"end")
                self.wait(lambda:not self.window.busy)
                self.assertEqual(self.window.entry.get(),remaining)
                self.assertNotIn("原问题已放回",self.window.status.get())
                self.assertIn(STOPPED,self.window.status.get())
                if remaining:
                    self.assertIn("当前草稿已保留",self.window.status.get())
                self.window.entry.delete(0,"end")
        self.assertEqual(len(self.requests),2)
        self.assertEqual(self.rows(),[(QUESTION,"","failed")]*2)
        self.assert_no_audio_or_rejected_text()

    def test_held_failure_after_esc_private_and_new_ticket_does_not_take_over(self):
        held = []
        def hold(kind,value):
            if value is first and kind in ("local_bilingual_rejected","ready"):
                held.append((kind,value))
                return True
            return False
        self.responses.put((REJECTED,False))
        first = self.send()
        self.hold = hold
        self.wait(lambda:len(held)>=2)
        self.assertEqual(held,[("local_bilingual_rejected",first),("ready",first)])
        self.window.stop()
        status = self.window.status.get()
        self.handle(*held[0])
        self.assertEqual(self.window.status.get(),status)
        self.assertEqual(self.window.entry.get(),"")
        self.handle(*held[1])
        self.wait(lambda:not self.window.busy)
        self.window.start("private")
        self.wait(lambda:not self.window.busy and self.window.private)
        status = self.window.status.get()
        self.handle(*held[0])
        self.assertEqual(self.window.status.get(),status)
        self.assertNotIn(STOPPED,self.transcript())
        self.window.start("private")
        self.wait(lambda:not self.window.busy and not self.window.private)
        self.window.voiced.set(False)
        self.responses.put((ACCEPTED,True))
        second = self.send()
        self.assertIsNot(first,second)
        self.wait(self.blocked.is_set)
        status = self.window.status.get()
        ticket = self.window.ticket
        self.handle(*held[0])
        self.assertIs(self.window.ticket,ticket)
        self.assertEqual(self.window.status.get(),status)
        self.assertEqual(self.window.entry.get(),"")
        self.release.set()
        self.wait(lambda:not self.window.busy)
        self.assertEqual(len(self.requests),2)
        self.assertIn(ACCEPTED["zh"],self.transcript())
        self.assert_no_audio_or_rejected_text()

    def test_esc_before_body_never_emits_a_language_failure(self):
        self.responses.put((REJECTED,True))
        self.send()
        self.wait(self.blocked.is_set)
        self.window.stop()
        self.release.set()
        self.wait(lambda:not self.window.busy)
        self.assertFalse(any(kind=="local_bilingual_rejected" for kind,_ in self.events))
        self.assertNotIn(STOPPED,self.transcript())
        self.assertEqual(self.window.entry.get(),"")
        self.assertEqual(self.rows(),[(QUESTION,"","stopped")])
        self.assertEqual(len(self.requests),1)
        self.assert_no_audio_or_rejected_text()

