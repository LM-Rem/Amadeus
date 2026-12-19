from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from amadeus.core import Chat, Store
from amadeus.cognition import project
from amadeus.providers import Mock
from amadeus.__main__ import memory_command


class Continuity(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "test.sqlite"
        self.now = 10000
        self.open()

    def open(self):
        self.store = Store(self.path)
        self.addCleanup(self.store.db.close)
        self.mem = self.store.memory
        self.chat = Chat(self.store, Mock(0), lang="dual", clock=lambda: self.now)

    def say(self, question):
        chunks = []
        self.chat.send(question, chunks.append)
        return "".join(chunks)

    def test_recall_across_restart_and_revision(self):
        rev = self.mem.put("mock", "面试", "周五", self.now)
        self.assertEqual(self.mem.put("mock", "面试", "周五", self.now), rev)
        self.assertIn("周五", self.say("面试何时"))
        self.store.db.close()
        self.open()
        self.mem.put("mock", "面试", "周一", self.now)
        self.assertEqual([f.value for f in self.mem.versions("mock","面试")], ["周一","周五"])
        with patch.object(self.chat.provider, "prepare", wraps=self.chat.provider.prepare) as prepare:
            self.assertIn("周一", self.say("面试何时"))
            self.assertNotIn("周五", str(prepare.call_args))

    def test_deletion_scope(self):
        for mode in ("mock", "deepseek"):
            self.mem.put(mode, "面试", "周五", self.now)
        self.say("面试")
        self.say("今天天气怎么样")
        self.assertEqual(self.mem.impact("mock","面试"), 1)
        self.mem.forget("mock","面试")
        self.assertEqual([r[0] for r in self.chat.history()], ["今天天气怎么样"])
        self.assertEqual(self.mem.versions("mock"), [])
        self.assertEqual(len(self.mem.versions("deepseek")), 1)
        self.assertNotIn("周五", self.say("面试"))
        self.assertEqual(self.store.db.execute("PRAGMA foreign_key_check").fetchall(), [])

    def test_elapsed_and_restart(self):
        self.say("今天好累")
        self.store.db.close()
        self.open()
        self.assertIn("慢慢说", self.say("嗯"))
        self.now += 3600
        self.assertNotIn("慢慢说", self.say("嗯"))
        self.assertAlmostEqual(project([(0,"joy")], 900).pleasure, .35)

    def test_isolated(self):
        self.mem.put("mock","称呼","小青", self.now)
        self.assertIn("小青", self.say("你好"))
        self.chat.toggle_private()
        self.assertNotIn("小青", self.say("你好"))
        self.say("今天好累")
        self.assertIn("慢慢说", self.say("嗯"))
        with patch("builtins.print"):
            memory_command(self.chat, "/remember 称呼 阿明")
        self.chat.toggle_private()
        self.assertNotIn("慢慢说", self.say("嗯"))
        self.assertIn("小青", self.say("你好"))

    def test_rollback_and_clear(self):
        self.chat.send("好累", lambda _: (_ for _ in ()).throw(KeyboardInterrupt()))
        self.assertFalse(self.mem.events("mock", self.now))
        self.mem.put("mock", "交流偏好", "只倾听", self.now)
        self.assertIn("慢慢说", self.say("嗯"))
        self.say("好累")
        self.store.clear("mock")
        for table in ("facts", "evidence", "impulses", "turns"):
            self.assertEqual(self.store.db.execute(f"SELECT count(*) FROM {table}").fetchone()[0], 0)

    def test_preference_validation(self):
        for key,value in [("称呼","不 合法"), ("交流偏好","unknown"), ("key","bad｜value")]:
            with self.assertRaises(ValueError):
                self.mem.put("mock",key,value,self.now)
