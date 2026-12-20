import json
import socket
import struct
from pathlib import Path
from tempfile import TemporaryDirectory
import time
from threading import Event
import unittest

from amadeus.phone import Bridge, Link, Outputs
from amadeus.playback import Speaker
from amadeus.providers import Mock
from amadeus.session import Session


class Samples:
    def __len__(self):
        return 2

    def __mul__(self, factor):
        return self

    def astype(self, kind):
        return self

    def tobytes(self):
        return bytes(4)


class FixtureVoice:
    rate = 44100

    def generate(self, line):
        return Samples()


class LinkTest(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.session = Session(Path(temp.name)/"test.sqlite", Mock(0))
        self.speaker = Speaker(lambda *_: None)
        self.addCleanup(self.speaker.close)
        self.addCleanup(self.finish)
        self.receive()
        self.link = Link(self.session, self.speaker)
        self.session.link = self.link
        self.session.request("link")
        self.bridge = Bridge(self.link, 0)
        self.addCleanup(self.bridge.close)
        self.wait("sync", "snapshot")

    def finish(self):
        self.session.request("exit")
        self.session.worker.join(3)
        self.assertFalse(self.session.worker.is_alive())

    def receive(self):
        events = {}
        while True:
            name, data = self.session.events.get(timeout=4)
            self.assertNotIn(name, ("error", "fatal", "phone_error"))
            if name == "ready":
                return events
            events[name] = data

    def act(self, op, value=None):
        self.session.request(op, value)
        return self.receive()

    def call(self, op, version=0, key="", text="", code=None):
        command = f"{code or self.link.code}\t{op}\t{version}\t{key}\t{text}".encode()
        with socket.create_connection(self.bridge.server_address, 3) as sock, sock.makefile("rb") as src:
            sock.sendall(struct.pack(">I", len(command)) + command)
            message = src.read(int.from_bytes(src.read(4), "big")).decode()
            status, version, body = message.split("\t", 2)
            size = int.from_bytes(src.read(4), "big")
            self.assertEqual(size, 4 if status == "audio" else 0)
            self.assertEqual(len(src.read(size)), size)
            return status, int(version), body

    def prepare_voice(self):
        self.session.provider.stream = lambda messages, emit: emit("朝だよ。｜早上好。\n昼だよ。｜中午好。\n夜だよ。｜晚上好。")
        self.link.voice_factory = FixtureVoice
        self.speaker.factory = FixtureVoice
        self.speaker.sink = lambda *_: None
        ticket = self.link.cancel_pc(starting=True)
        self.act("send", "分三段打招呼")
        self.assertEqual(len(self.link.blocks), 3)
        return ticket, self.call("sync")[1]

    def test_local_note_review_not_forwarded(self):
        _, version, _ = self.call("sync")
        for query in ("回顾经历「北辰」"," 振り返る「北辰」","回忆经历「北辰」","「北辰」后来有更正吗？"):
            self.assertEqual(self.call("send",version,"a"*32,query)[0],"invalid")
            self.assertIsNone(self.link.pending)

    def test_duplex_resume_only_drained_sentences(self):
        ticket, version = self.prepare_voice()
        second = Event()
        played = []
        def sink(samples, rate, stop):
            played.append("pc")
            if len(played) == 2:
                second.set()
                stop.wait(4)
        self.speaker.sink = sink
        for i, line in enumerate(self.link.blocks, 1):
            self.assertTrue(self.link.outputs.submit(ticket, i, line))
        self.assertTrue(second.wait(3))
        status, epoch, position = self.call("take_next", version)
        self.assertEqual((status, position), ("ok","2"))
        self.assertTrue(ticket.is_set())
        self.assertIsNone(self.link.resume_pc()[0])
        self.assertEqual(self.call("drain",epoch,"2")[0], "stale")
        self.assertEqual(self.call("next_audio",epoch,"3")[0], "stale")
        self.assertEqual(self.call("next_audio",epoch,"2")[0], "audio")
        self.assertEqual(self.call("drain",epoch,"2"), ("next",epoch,"3"))
        self.assertEqual(self.call("drain",epoch,"2")[0], "stale")
        self.assertEqual(self.call("next_audio",epoch,"3")[0], "audio")
        self.assertEqual(self.call("release",epoch)[0], "ok")
        self.assertEqual(self.call("drain",epoch,"3")[0], "stale")
        resumed, _ = self.link.resume_pc()
        self.assertIsNotNone(resumed)
        for _ in range(100):
            if self.speaker.drained_for(resumed):
                break
            time.sleep(.01)
        self.assertEqual(self.speaker.drained_for(resumed), {3})
        self.assertEqual(len(played), 3)
        self.assertEqual(self.call("take_next",version)[0], "finished")
        self.assertTrue(self.link.outputs.pc_active)
        self.assertEqual(self.act("center")["center"].turn_count, 1)

    def test_interrupted_and_expired_audio_never_advances(self):
        _, version = self.prepare_voice()
        _, epoch, _ = self.call("take_next",version)
        self.assertEqual(self.call("next_audio",epoch,"1")[0],"audio")
        self.assertEqual(self.call("release",epoch)[0],"ok")
        _, newer, pos = self.call("take_next",version)
        self.assertEqual(pos, "1")
        self.assertEqual(self.call("drain",epoch,"1")[0],"stale")
        for i in ("1","2","3"):
            self.assertEqual(self.call("next_audio",newer,i)[0],"audio")
            self.assertEqual(self.call("drain",newer,i)[0],"finished" if i=="3" else "next")
        self.assertEqual(self.call("release",newer)[0],"ok")
        self.assertEqual(self.call("take_next",version)[0],"finished")
        self.act("private")
        self.assertFalse(self.link.blocks)
        self.assertEqual(self.call("next_audio",newer,"1")[0],"locked")

    def test_new_turn_rejects_issued_receipt(self):
        _, version = self.prepare_voice()
        _, epoch, _ = self.call("take_next",version)
        self.assertEqual(self.call("next_audio",epoch,"1")[0],"audio")
        self.act("send", "换一个话题")
        self.assertEqual(self.call("drain",epoch,"1")[0],"stale")
        self.assertEqual(self.link.cursor,0)
        self.assertEqual(self.call("beat",epoch)[0],"stale")

    def test_return_waits_for_stop_and_is_cancelable(self):
        _, version = self.prepare_voice()
        _, epoch, _ = self.call("take_next",version)
        self.assertEqual(self.call("next_audio",epoch,"1")[0],"audio")
        self.assertEqual(self.call("drain",epoch,"1")[0],"next")
        claim = self.link.request_return()
        self.assertIsNotNone(claim)
        self.assertIsNone(self.link.poll_return(claim))
        self.assertEqual(self.call("beat",epoch)[0],"stale")
        self.assertIsNone(self.link.poll_return(claim))
        self.assertEqual(self.call("release",epoch)[0],"ok")
        self.assertEqual(self.call("take_next",version)[0],"busy")
        ticket, _ = self.link.poll_return(claim)
        self.assertIsNotNone(ticket)
        for _ in range(100):
            if 3 in self.speaker.drained_for(ticket):
                break
            time.sleep(.01)
        self.assertEqual(self.speaker.drained_for(ticket), {2,3})
        self.assertEqual(self.link.poll_return(claim),(None,""))
        self.act("send","另一轮")
        version = self.call("sync")[1]
        _, epoch, _ = self.call("take_next",version)
        claim = self.link.request_return()
        self.link.cancel_pc(stop_remote=True)
        self.assertEqual(self.call("release",epoch)[0],"ok")
        self.assertEqual(self.link.poll_return(claim),(None,""))

    def test_delete_during_remote_synthesis_rejects_late_clip(self):
        self.act("send","明天有面试")
        _, epoch, _ = self.call("take_next",self.call("sync")[1])
        class WithdrawDuringSynthesis(FixtureVoice):
            def generate(voice, line):
                self.act("forget","面试")
                return Samples()
        self.link.voice_factory = WithdrawDuringSynthesis
        self.assertEqual(self.call("next_audio",epoch,"1")[0],"stale")
        self.assertEqual(self.call("drain",epoch,"1")[0],"stale")
        self.assertFalse(self.link.blocks)

    def wait(self, op, status, **kwargs):
        for _ in range(100):
            result = self.call(op, **kwargs)
            if result[0] == status:
                return result
            time.sleep(.01)
        self.fail(result[0])

    def test_two_way_retry_deletion(self):
        first = self.call("sync")[1]
        self.act("send", "明天有面试")
        _, version, content = self.call("sync", first)
        self.assertIn("近期安排", content)
        self.assertEqual(self.call("sync", version), ("same", version, ""))
        key = "1"*32
        self.assertEqual(self.call("send", first, key, "改到后天")[0], "stale")
        send = ("send", version, key, "改到后天")
        self.assertEqual(self.call(*send)[0], "pending")
        self.wait("result", "done", key=key)
        self.assertEqual(self.call(*send)[0], "done")
        self.assertEqual(self.call("send", version, key, "取消了")[0], "conflict")
        self.assertEqual(len(self.act("detail", "面试")["detail"][1]), 2)
        _, rev, content = self.call("sync", version)
        self.assertIn("改到后天", content)
        self.act("forget", "面试")
        self.assertEqual(self.call("sync", rev)[2], "")
        self.assertEqual(self.call(*send)[0], "done")
        self.assertEqual(self.call("sync")[2], "")

    def test_agenda_choices_are_versioned_and_scoped(self):
        self.act("send","明天有面试")
        old = self.call("sync")[1]
        self.assertEqual(self.call("agenda",old,code="wrong")[0],"denied")
        self.assertEqual(self.call("agenda",old,text="面试")[0],"invalid")
        status, version, data = self.call("agenda",old)
        self.assertEqual((status,version),("agenda",old))
        item, = json.loads(data)
        self.assertEqual(set(item),{"key","due"})
        self.assertEqual(item["key"],"面试")
        self.act("send","面试改到后天")
        self.assertEqual(self.call("agenda",old)[0],"stale")
        new = self.call("sync")[1]
        updated, = json.loads(self.call("agenda",new)[2])
        self.assertNotEqual(updated["due"],item["due"])
        self.assertEqual(self.call("send",old,"e"*32,"面试原定哪天，现在呢？")[0],"stale")
        self.assertEqual(self.call("send",new,"f"*32,"面试原定哪天，现在呢？")[0],"pending")
        self.wait("result","done",key="f"*32)
        self.assertEqual(len(self.link.blocks),2)
        self.assertIn(item["due"],self.link.blocks[0])
        self.assertIn(updated["due"],self.link.blocks[1])
        self.act("mute",("面试",True))
        self.assertEqual(self.call("agenda",self.call("sync")[1])[2],"[]")
        self.act("private")
        self.assertEqual(self.call("agenda",new)[0],"locked")
        self.act("private")
        self.act("forget","面试")
        self.assertEqual(self.call("agenda",self.call("sync")[1])[2],"[]")
        self.assertNotIn("面试",self.call("sync")[2])

    def test_change_history_pause_drops_snapshot_and_playback_until_resume(self):
        self.act("send", "不相关的合成书签")
        self.act("send", "明天有面试")
        self.act("send", "面试改到后天，因为考场维修")
        question = "面试改了几次，分别为什么？"
        version = self.call("sync")[1]
        self.assertEqual(self.call("send",version,"a"*32,question)[0],"pending")
        self.wait("result","done",key="a"*32)
        _, active, text = self.call("sync")
        self.assertIn("改期有1次", text)
        self.assertIn("考场维修", text)
        self.assertTrue(self.link.blocks)
        self.act("mute",("面试",True))
        _, paused, text = self.call("sync",active)
        self.assertIn("不相关的合成书签", text)
        for part in ("面试", "改期有1次", "考场维修"):
            self.assertNotIn(part, text)
        self.assertFalse(self.link.reading or self.link.blocks or self.link.turn_id)
        self.assertEqual(self.call("take_next",paused)[0],"unavailable")
        self.assertEqual(self.call("send",active,"b"*32,question)[0],"stale")
        self.act("mute",("面试",False))
        self.assertIn("改期有1次",self.call("sync",paused)[2])
        self.act("forget","面试")
        self.assertNotIn("考场维修", self.call("sync")[2])
        self.assertNotIn("改期有1次", self.call("sync")[2])

    def test_mute_during_synthesis_rejects_audio_and_does_not_backfill_history(self):
        self.act("send", "超过窗口的合成旧记录")
        for index in range(11):
            self.act("send", f"合成对照第{index}条")
        self.act("send", "明天有答辩")
        _, version, before = self.call("sync")
        self.assertNotIn("超过窗口", before)
        self.assertIn("明天有答辩", before)

        class PauseDuringSynthesis(FixtureVoice):
            def generate(voice, line):
                self.act("mute", ("答辩", True))
                return Samples()

        self.link.voice_factory = PauseDuringSynthesis
        status, epoch, _ = self.call("take_next", version)
        self.assertEqual(status, "ok")
        self.assertEqual(self.call("next_audio", epoch, "1")[0], "stale")
        self.assertEqual(self.call("drain", epoch, "1")[0], "stale")
        self.assertEqual(self.call("beat", epoch)[0], "stale")
        _, current, after = self.call("sync", version)
        self.assertNotIn("超过窗口", after)
        self.assertNotIn("答辩", after)
        self.assertIn("合成对照第0条", after)
        self.assertEqual(self.call("audio", current)[0], "unavailable")

    def test_isolation(self):
        self.assertEqual(self.call("sync", code="wrong"), ("denied", 0, ""))
        self.act("private")
        self.act("send", "私密内容")
        self.assertEqual(self.call("sync"), ("locked", 0, ""))
        self.assertEqual(self.call("send", 0, "a"*32, "禁止写入")[0], "locked")
        self.act("private")
        self.assertEqual(self.call("sync")[2], "")

    def test_invalidate_voice(self):
        self.act("send", "明天有面试")
        _, version, _ = self.call("sync")
        status, epoch, _ = self.call("take", version)
        self.assertEqual(status, "ok")
        self.assertEqual(self.call("beat", epoch)[0], "ok")
        self.assertEqual(self.call("take", version)[0], "busy")
        self.act("forget", "面试")
        self.assertEqual(self.call("beat", epoch)[0], "stale")
        self.assertEqual(self.call("release", epoch)[0], "ok")
        self.assertEqual(self.call("beat", epoch)[0], "stale")

    def test_pc_heartbeat_timeout(self):
        now = 0
        out = Outputs(self.speaker, lambda: now)
        ticket = self.speaker.ticket
        now = 3
        out.heartbeat()
        now = 6
        out.check()
        self.assertFalse(ticket.is_set())
        now = 7
        out.check()
        self.assertTrue(ticket.is_set())
        self.assertFalse(out.submit(ticket, 1, "old"))
        out.heartbeat()
        self.assertFalse(out.submit(ticket, 1, "late"))
        self.assertTrue(out.pc_active)

    def test_loss_and_late_renewal(self):
        now = 0
        out = Outputs(self.speaker, lambda: now)
        now = 6
        epoch = out.take()
        self.assertIsNotNone(epoch)
        now = 9
        self.assertTrue(out.control("beat", epoch))
        self.assertIsNone(out.take())
        now = 13
        self.assertFalse(out.control("beat", epoch))
        self.assertEqual(out.core.current().device_id, "pc")
        newer = out.take()
        self.assertGreater(newer, epoch)
        self.assertFalse(out.control("release", epoch))
        self.assertTrue(out.control("release", newer))
