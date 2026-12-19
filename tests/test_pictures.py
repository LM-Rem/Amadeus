import json
import os
import sqlite3
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
import unittest
from unittest.mock import patch

from amadeus.core import Chat, Store, Refused, cli_store
from amadeus.local import GEMMA, Ollama, decode_pair
from amadeus.pictures import ask, dimensions, MAX_IMAGE
from amadeus.providers import Mock
from research.personality.model_trial import panel


def respond(request, emit):
    emit("赤い棒が高い。｜红柱较高。")


class PictureTest(unittest.TestCase):
    def setUp(self):
        self.store = Store(":memory:")
        self.addCleanup(self.store.db.close)
        self.provider = Ollama(GEMMA)
        self.chat = Chat(self.store,self.provider,"dual")
        self.image = panel(False)
        self.stop = Event()

    def test_authorization(self):
        for provider in (Mock(0), Ollama()):
            with self.assertRaises(Refused):
                ask(Chat(self.store,provider), "看图",self.image,self.stop)
        self.chat.toggle_private()
        with patch.object(self.provider,"stream") as stream:
            with self.assertRaises(Refused):
                ask(self.chat,"看图",self.image,self.stop)
            stream.assert_not_called()
        self.assertFalse(self.store.recent("ollama"))

    def test_limits(self):
        for value in (b"", b"not an image", self.image + bytes(MAX_IMAGE),
                      self.image[:16] + bytes(8) + self.image[24:]):
            with self.assertRaises(Refused):
                dimensions(value)
        with self.assertRaises(Refused):
            ask(self.chat," ",self.image,self.stop)

    def test_image_label_validation(self):
        labels = json.dumps({"ja":"27、赤色、左。","zh":"27、红色、左。"})
        self.assertEqual(decode_pair(labels,picture=True),"27、赤色、左。｜27、红色、左。")
        self.assertEqual(decode_pair('{"ja":"27","zh":"27"}',picture=True),"27｜27")
        with self.assertRaises(Refused):
            decode_pair(labels)
        for text in ('{"ja":"27","zh":"45"}','{"ja":"  ","zh":"  "}', '{"ja":"test","zh":"测试"}'):
            with self.assertRaises(Refused):
                decode_pair(text,picture=True)

    def test_write_failure_is_atomic(self):
        self.store.db.execute("""CREATE TRIGGER refuse_picture BEFORE INSERT ON pictures
            BEGIN SELECT RAISE(ABORT,'simulated'); END""")
        with patch.object(self.provider,"stream",side_effect=respond), self.assertRaises(sqlite3.IntegrityError):
            ask(self.chat,"看图",self.image,self.stop)
        for table in ("turns","episode_time","pictures"):
            self.assertFalse(self.store.db.execute(f"SELECT 1 FROM {table}").fetchone())

    def test_isolated_source_and_deletion(self):
        mem = self.store.memory
        mem.put("ollama","称呼","测试甲",1)
        with patch.object(self.provider,"stream",side_effect=respond) as stream:
            self.chat.send("合成旧对话",lambda _: None)
            ask(self.chat,"我喜欢咖啡",self.image,self.stop)
            request = json.loads(stream.call_args.args[0])
            self.assertEqual(len(request["messages"]),2)
            self.assertNotIn("合成旧对话", str(request))
            self.assertNotIn("测试甲", str(request))
            self.assertEqual(len(request["messages"][1]["images"]),1)
            self.assertEqual(request["messages"][1]["content"], "我喜欢咖啡")
            self.assertFalse(mem.versions("ollama","咖啡"))
            self.chat.send("你好呀",lambda _: None)
            followup = json.loads(stream.call_args.args[0])
            self.assertNotIn("我喜欢咖啡", str(followup))
            self.assertNotIn("images", str(followup))
        history = self.store.timeline
        row, = history.find("ollama","图片")
        self.assertTrue(row.picture)
        self.assertEqual(history.picture("ollama",row.seq),self.image)
        with self.assertRaises(ValueError):
            history.picture("mock",row.seq)
        history.erase("ollama",history.preview("ollama",row.seq))
        history.build()
        self.assertFalse(history.find("ollama","图片"))
        self.assertFalse(self.store.db.execute("SELECT 1 FROM pictures").fetchone())
        with self.assertRaises(ValueError):
            history.picture("ollama",row.seq)

    def test_cancel_and_invalid_pair(self):
        self.stop.set()
        with patch.object(self.provider,"stream") as stream:
            self.assertIsNone(ask(self.chat,"看图",self.image,self.stop))
            stream.assert_not_called()
        self.stop.clear()
        def late(request,emit):
            self.stop.set()
            respond(request,emit)
        with patch.object(self.provider,"stream",side_effect=late):
            self.assertIsNone(ask(self.chat,"看图",self.image,self.stop))
        self.stop.clear()
        with patch.object(self.provider,"stream",side_effect=lambda _,emit:emit("1です。｜2。")):
            with self.assertRaises(Refused):
                ask(self.chat,"看图",self.image,self.stop)
        self.assertFalse(self.store.recent("ollama"))
        self.assertFalse(self.store.db.execute("SELECT 1 FROM pictures").fetchone())

    def test_clear(self):
        with patch.object(self.provider,"stream",side_effect=respond):
            ask(self.chat,"看图",self.image,self.stop)
        self.store.clear("ollama")
        self.assertFalse(self.store.db.execute("SELECT 1 FROM pictures").fetchone())

    @unittest.skipUnless(os.name == "nt", "Windows DPAPI")
    def test_restore_after_deletion(self):
        with TemporaryDirectory() as tmp, patch.object(self.provider,"stream",side_effect=respond):
            path = Path(tmp)/"fixture.sqlite"
            with cli_store(path) as store:
                chat = Chat(store,self.provider,"dual")
                ask(chat,"合成甲",self.image,self.stop)
                store.archive.export()
                ask(chat,"合成乙",panel(True),self.stop)
                old, = store.timeline.find("ollama","合成甲")
                store.timeline.erase("ollama",store.timeline.preview("ollama",old.seq))
                store.archive.verify()
            path.rename(path.with_suffix(".original"))
            with cli_store(path,recover=True) as store:
                store.timeline.build()
                row, = store.timeline.find("ollama","图片")
                self.assertIn("合成乙",row.question)
                self.assertEqual(store.timeline.picture("ollama",row.seq),panel(True))
                with self.assertRaises(ValueError):
                    store.timeline.picture("ollama",old.seq)
