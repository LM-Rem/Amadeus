"""Local synthetic checks for consented Link pairing renewal; no network or devices."""
from contextlib import closing
import gc
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from threading import Event, Thread
from time import monotonic, sleep
import tkinter as tk
import unittest
from unittest.mock import patch

from amadeus import desktop
from amadeus.phone import Link, Outputs, TTL
from amadeus.playback import Speaker
from amadeus.providers import Mock
from amadeus.session import Session
from tests.test_phone import FixtureVoice

THREE = "朝だよ。｜早上好。\n昼だよ。｜中午好。\n夜だよ。｜晚上好。"


class RenewalTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)/"fixture.sqlite"
        self.session = Session(self.path,Mock(0))
        self.speaker = Speaker(lambda *_:None,FixtureVoice,sink=lambda *_:None)
        self.addCleanup(self.speaker.close)
        self.addCleanup(self.finish)
        self.receive()
        self.link = Link(self.session,self.speaker,voice=FixtureVoice)
        self.now = 10
        self.link.outputs = Outputs(self.speaker,clock=lambda:self.now)
        self.session.link = self.link
        self.session.provider.stream = lambda _request,emit:emit(THREE)
        self.link.cancel_pc(starting=True)
        self.session.request("send","现有一条合成记录")
        self.receive()
        self.assertEqual(len(self.link.blocks),3)

    def finish(self):
        self.session.request("exit")
        self.session.worker.join(3)
        self.assertFalse(self.session.worker.is_alive())

    def receive(self):
        for _ in range(20):
            name,value = self.session.events.get(timeout=4)
            self.assertNotIn(name,("error","phone_error","fatal"))
            if name=="ready":
                return
        self.fail("No Session acknowledgement")

    def request(self, op, version=0, key="",value="", *, code=None):
        return self.link.handle(f"{code or self.link.code}\t{op}\t{version}\t{key}\t{value}".encode())

    def status(self,*args,**kwargs):
        return self.request(*args,**kwargs)[0].split(b"\t",1)[0].decode()

    def rows(self):
        with closing(sqlite3.connect(self.path.resolve().as_uri()+"?mode=ro",uri=True)) as db:
            return db.execute("SELECT question,answer,status FROM turns ORDER BY seq").fetchall()

    def test_old_code_loses_each_scope_but_pocket_and_text_do_not_change(self):
        old = self.link.code
        original = self.rows()
        self.link.pocket.backup = True
        pocket_code = self.link.authorize_pocket()
        self.assertTrue(bool(pocket_code))
        self.assertEqual(self.status("pocket_view",code=pocket_code),"pocket_state")
        pocket_before = self.link.pocket.state,self.link.pocket.version
        self.assertTrue(self.link.replace_link_code() != old)
        for op in ("sync","agenda","send","result","take_next","next_audio","beat","release","drain"):
            self.assertEqual(self.request(op,code=old),(b"denied\t0\t",b""))
        self.assertEqual(self.status("pocket_view",code=pocket_code),"pocket_state")
        self.assertEqual((self.link.pocket.state,self.link.pocket.version),pocket_before)
        self.assertEqual(self.status("sync"),"snapshot")
        self.assertEqual(self.rows(),original)

    def test_recovery_waits_for_old_lease_and_invalidates_its_frames(self):
        code = self.link.code
        epoch = int(self.request("take_next",self.link.version)[0].split(b"\t")[1])
        self.assertEqual(self.status("next_audio",epoch,"1"),"audio")
        self.assertEqual(self.status("drain",epoch,"1"),"next")
        self.assertEqual(self.link.cursor,1)
        self.link.replace_link_code()
        self.assertEqual(self.status("beat",epoch,code=code),"denied")
        self.assertEqual(self.status("release",epoch),"stale")
        self.assertEqual(self.status("drain",epoch,"2"),"stale")
        self.assertIsNone(self.link.resume_pc()[0])
        self.assertEqual(self.status("take_next",self.link.version),"busy")
        self.now += TTL - .001
        self.link.outputs.heartbeat()
        self.assertIsNone(self.link.resume_pc()[0])
        self.now += .002
        self.link.outputs.heartbeat()
        ticket, message = self.link.resume_pc()
        self.assertIsNotNone(ticket)
        self.assertIn("2 / 3",message)
        self.assertEqual(self.link.cursor,1)

    def test_audio_that_finishes_after_rotation_discards_old_generation(self):
        started,complete = Event(),Event()
        class Deferred(FixtureVoice):
            def generate(self,line):
                started.set()
                if not complete.wait(3):
                    raise RuntimeError("synthetic timeout")
                return super().generate(line)
        self.link.voice_factory = Deferred
        answer = []
        worker = Thread(target=lambda:answer.append(self.request("audio",self.link.version)))
        worker.start()
        try:
            self.assertTrue(started.wait(2))
            self.link.replace_link_code()
        finally:
            complete.set()
            worker.join(3)
        self.assertFalse(worker.is_alive())
        self.assertEqual(answer,[(b"stale\t0\t",b"")])
        self.assertEqual(self.status("audio",self.link.version),"audio")

    def test_pending_old_message_is_canceled_without_deleting_history(self):
        captured,release = Event(),Event()
        def waiting(_request,emit):
            captured.set()
            if not release.wait(3):
                raise RuntimeError("synthetic timeout")
            emit(THREE)
        self.session.provider.stream = waiting
        old,original = self.link.code,self.rows()
        self.assertEqual(self.status("send",self.link.version,"d"*32,"等待中的合成消息"),"pending")
        try:
            self.assertTrue(captured.wait(2))
            pending = self.link.pending[1]
            self.link.replace_link_code()
            self.assertTrue(pending.is_set())
            self.assertEqual(self.status("result",0,"d"*32,code=old),"denied")
        finally:
            release.set()
        until = monotonic()+4
        while self.link.pending and monotonic()<until:
            sleep(.008)
        self.assertIsNone(self.link.pending)
        self.assertEqual([row for row in self.rows() if row[-1]=="done"],original)

    def test_started_read_only_reply_discarded_before_fresh_pair_snapshot(self):
        self.session.request("send","我准备整理一本旅行相册")
        self.receive()
        history = self.rows()
        reached, release = Event(),Event()
        original_publish = self.link.publish
        holder = []
        def delayed(chat, **kwargs):
            if chat.recollection is not None:
                holder.append(chat)
                reached.set()
                if not release.wait(3):
                    raise RuntimeError("synthetic deadline")
            return original_publish(chat,**kwargs)
        with patch.object(self.link,"publish",side_effect=delayed):
            self.assertEqual(self.status("send",self.link.version,"a"*32,"上次旅行相册做到哪了？"),"pending")
            try:
                self.assertTrue(reached.wait(2))
                self.link.replace_link_code()
            finally:
                release.set()
            until = monotonic()+4
            while self.link.pending and monotonic()<until:
                sleep(.008)
        self.assertIsNone(self.link.pending)
        self.assertEqual(self.rows(),history)
        self.assertNotIn("本次只读查询".encode(),self.request("sync")[0])
        self.assertIsNone(holder[0].project_focus)
        self.assertEqual(self.status("send",self.link.version,"b"*32,"上次旅行相册做到哪了？"),"pending")
        until = monotonic()+4
        while self.link.pending and monotonic()<until:
            sleep(.008)
        self.assertIsNone(self.link.pending)
        self.assertIn("本次只读查询".encode(),self.request("sync")[0])
        self.assertEqual(self.rows(),history)

    def test_refuses_replacement_while_private_or_disabled(self):
        old = self.link.code
        self.link.suspend()
        self.assertIsNone(self.link.replace_link_code())
        self.assertTrue(self.link.code == old)


class RenewalWindowTest(unittest.TestCase):
    def test_confirmation_controls_replacement_without_opening_transport(self):
        try:
            root = tk.Tk()
        except tk.TclError:
            self.skipTest("Tk display unavailable")
        root.withdraw()
        errors=[]
        root.report_callback_exception=lambda _cls,obj,_tb:errors.append(obj)
        with TemporaryDirectory() as temp:
            class InertBridge:
                def __init__(self,link): self.link = link
                def close(self):
                    self.link.closed = True
                    self.link.suspend()
            with patch.object(desktop,"attach_window_layout",return_value=None), \
                 patch("amadeus.phone.Bridge",InertBridge), \
                 patch.object(desktop,"JapaneseVoice",side_effect=AssertionError("unexpected audio")):
                session = Session(Path(temp)/"fixture.sqlite",Mock(0))
                window = desktop.Window(root,session)
                try:
                    window.enable_phone()
                    until = monotonic()+4
                    while (window.busy or window.bridge.link.private) and monotonic()<until:
                        root.update()
                        sleep(.005)
                    link = window.bridge.link
                    self.assertFalse(link.private)
                    phone, = [child for child in window.top.winfo_children()
                              if isinstance(child,tk.Button) and child.cget("text")=="手机"]
                    phone.invoke()
                    modal, = [child for child in root.winfo_children() if isinstance(child,tk.Toplevel)]
                    control, = [child for child in modal.winfo_children()
                                if isinstance(child,tk.Button) and child.cget("text")=="更新对话与朗读码…"]
                    old = link.code
                    with patch.object(desktop.messagebox,"askyesno",return_value=False) as confirm:
                        control.invoke()
                        self.assertIn("连接电脑记忆",confirm.call_args.args[1])
                    self.assertTrue(link.code == old)
                    with patch.object(desktop.messagebox,"askyesno",return_value=True):
                        control.invoke()
                    self.assertTrue(link.code != old)
                    field,_ = [child for child in modal.winfo_children() if isinstance(child,tk.Entry)]
                    self.assertTrue(field.get() == link.code)
                    self.assertFalse(errors)
                    modal.destroy()
                finally:
                    window.close()
                    window.speaker.close()
                    session.worker.join(4)
                    self.assertFalse(session.worker.is_alive())
                    # The next fixture runs a playback worker; dispose Tcl-owned
                    # objects on this very thread before its GC can visit them.
                    window.speaker.on_failure = window.speaker.notify = None
                    window.speaker.factory = window.speaker.sink = None
                    session.link = None
                    phone = modal = control = field = _ = confirm = link = None
                    window = root = session = None
                    gc.collect()
