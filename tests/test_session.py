from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
import unittest
from unittest.mock import patch

from amadeus.session import Session
from amadeus.providers import Mock
from amadeus.core import Store


class SessionTest(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "session.sqlite"
        self.session = Session(self.path, Mock(0))
        self.addCleanup(self.finish)
        self.assertEqual(self.receive(), {"history": []})

    def finish(self):
        self.session.request("exit")
        self.session.worker.join(3)
        self.assertFalse(self.session.worker.is_alive())

    def receive(self):
        received = {}
        while True:
            kind, result = self.session.events.get(timeout=3)
            if kind == "ready":
                return received
            self.assertNotEqual(kind, "fatal", result)
            received[kind] = result

    def act(self, name, value=None):
        self.session.request(name, value)
        return self.receive()

    def test_correct_source_forget(self):
        self.act("send", "我喜欢咖啡")
        before = self.act("detail", "咖啡")["detail"]
        self.assertIn("我喜欢咖啡", before[1][0][1])
        self.assertEqual(self.act("mute", ("咖啡",True)), {"muted":True})
        self.assertTrue(self.act("detail","咖啡")["detail"][3])
        self.assertEqual(self.act("correct", ("咖啡","已戒咖啡"))["memory"][0].value, "已戒咖啡")
        detail = self.act("detail", "咖啡")["detail"]
        self.assertEqual(len(detail[1]), 2)
        self.assertIn("手动记录", detail[1][0][1])
        self.assertEqual(self.act("forget", "咖啡"), {"memory": [], "history": []})
        self.assertIn("error", self.act("correct", ("面试", "下周一")))

    def test_agenda(self):
        self.act("send", "后天有考试")
        self.act("send", "明天有面试")
        plans, hidden = self.act("agenda")["agenda"]
        self.assertEqual([f.key for f in plans], ["面试", "考试"])
        self.assertFalse(hidden)
        self.act("send", "面试取消了")
        self.act("mute", ("考试", True))
        plans, hidden = self.act("agenda")["agenda"]
        self.assertEqual([f.key for f in plans], ["考试"])
        self.assertEqual(hidden, {"考试"})
        self.act("mute", ("考试", False))
        self.assertFalse(self.act("agenda")["agenda"][1])
        self.act("private")
        self.assertIn("error", self.act("agenda"))

    def test_review(self):
        self.act("send", "我喜欢咖啡")
        self.assertEqual(self.act("review", ("week", None))["review"].topics[0].key, "咖啡")
        self.act("mute", ("咖啡", True))
        self.assertFalse(self.act("review", ("year", None))["review"].topics)
        self.assertIn("error", self.act("review", ("month", "2026-02-29")))

    def test_private(self):
        self.act("send", "你好")
        self.assertEqual(self.act("private"), {"private":True, "history":[]})
        self.act("send", "我喜欢咖啡")
        for action in ("memory","review","transcribe","correct","forget","detail","mute","find","preview","erase",
                       "picture","view_picture"):
            self.assertIn("error", self.act(action, "咖啡"))
        self.assertEqual(len(self.act("private")["history"]), 1)
        self.assertEqual(self.act("memory"), {"memory":[]})
        self.assertEqual(self.act("find", ("你好",None))["matches"][1][0].question, "你好")
        plan = self.act("preview",1)["confirm_erase"]
        self.assertEqual(self.act("erase",plan), {"history":[], "erased":1})

    def test_stop_before_pair(self):
        started, resume = Event(), Event()
        def stream(request, emit):
            emit("未配对")
            started.set()
            resume.wait(2)
            emit("｜译文")
        self.session.provider.stream = stream
        stop = self.session.request("send", "我喜欢喝咖啡")
        self.assertTrue(started.wait(2))
        stop.set()
        resume.set()
        self.assertEqual(self.receive(), {})
        self.assertEqual(self.act("memory"), {"memory":[]})
        db = Store(self.path)
        self.addCleanup(db.db.close)
        self.assertEqual(db.recent("mock")[0][1:], ("", "stopped"))

    def test_audio_only_stages_a_draft(self):
        with patch("amadeus.session.Transcriber"), patch("amadeus.session.recognize",return_value="明天有面试") as decode:
            pcm = bytearray(9600)
            self.assertEqual(self.act("pcm",pcm),{"draft":"明天有面试"})
            self.assertFalse(pcm)
            self.assertEqual(self.act("memory"),{"memory":[]})
            self.act("private")
            pcm = bytearray(9600)
            self.assertIn("error",self.act("pcm",pcm))
            self.assertFalse(pcm)
            decode.assert_called_once()
            self.assertFalse(self.act("private")["history"])
