import socket
import struct
from pathlib import Path
from tempfile import TemporaryDirectory
import time
import unittest

from amadeus.phone import Bridge, Link, Outputs
from amadeus.playback import Speaker
from amadeus.providers import Mock
from amadeus.session import Session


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
            self.assertEqual(src.read(4), bytes(4))
            status, version, body = message.split("\t", 2)
            return status, int(version), body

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
