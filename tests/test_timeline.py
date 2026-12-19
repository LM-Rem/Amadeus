from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from amadeus.core import Chat, Store
from amadeus.providers import Mock
from amadeus.__main__ import memory_command


class TimelineTest(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "history.sqlite3"
        self.store = Store(self.path)
        self.addCleanup(self.store.db.close)
        self.chat = Chat(self.store, Mock(0), "dual", lambda: 1700000000)
        self.timeline = self.store.timeline

    def say(self, text):
        self.chat.send(text,lambda _: None)

    def test_literal_unicode_and_both_speakers(self):
        self.say("你好")
        self.say('猫と珈琲 " OR * ＡＢＣ')
        self.say("甲乙，乙丙")
        for text in ("珈琲", "猫", '" OR *', "abc", "と珈", "アマデウス"):
            found = self.timeline.find("mock",text)
            self.assertEqual(len(found),1,text)
            self.assertEqual(found[0].stamp,1700000000)
        self.assertFalse(self.timeline.find("mock","甲乙丙"))
        self.assertFalse(self.timeline.find("ollama","猫"))
        for text in ("", "  ", "啊"*65):
            with self.assertRaises(ValueError):
                self.timeline.find("mock",text)

    def test_previous_pages_and_rebuild(self):
        for i in range(25):
            self.say(f"临时编号{i}")
        first = self.timeline.find("mock","编号")
        self.assertEqual([x.seq for x in first],list(range(25,15,-1)))
        second = self.timeline.find("mock","编号",first[-1].seq)
        self.assertEqual([x.seq for x in second],list(range(15,5,-1)))
        self.timeline.build()
        self.assertEqual(self.timeline.find("mock","编号"),first)
        self.store.db.close()
        reopened = Store(self.path)
        self.addCleanup(reopened.db.close)
        reopened.clear("mock")
        self.assertFalse(reopened.timeline.find("mock","编号"))
        self.assertEqual(reopened.db.execute("SELECT count(*) FROM episode_search").fetchone()[0],0)
        self.assertEqual(reopened.db.execute("SELECT count(*) FROM episode_time").fetchone()[0],0)

    def test_deleted_source_and_private(self):
        self.timeline.build()
        self.say("我喜欢咖啡")
        self.say("咖啡")
        self.store.memory.mute("mock","咖啡",True)
        self.assertEqual(len(self.timeline.find("mock","咖啡")),2)
        self.chat.toggle_private()
        self.say("仅私密猫")
        with patch.object(self.timeline,"find",side_effect=AssertionError), patch("builtins.print"):
            memory_command(self.chat,"/find 咖啡")
        self.chat.toggle_private()
        self.assertFalse(self.timeline.find("mock","仅私密猫"))
        self.store.memory.forget("mock","咖啡")
        for rebuild in (False,True):
            if rebuild:
                self.timeline.build()
            self.assertFalse(self.timeline.find("mock","咖啡"))
            self.assertEqual(self.store.db.execute("SELECT count(*) FROM episode_search").fetchone()[0],0)

    def test_time_unknown_and_transaction(self):
        db = self.store.db
        with db:
            db.execute("INSERT INTO turns(id,provider,question,status) VALUES('test','mock','旧条目','done')")
        self.assertIn("未知", self.timeline.find("mock","旧条目")[0].when())
        with self.assertRaises(RuntimeError), db:
            db.execute("DELETE FROM turns")
            raise RuntimeError()
        self.assertTrue(self.timeline.find("mock","旧条目"))

    def test_erase_quotes_and_stale_confirmation(self):
        self.say("合成的纸船")
        plan = self.timeline.preview("mock", 1)
        self.say("上一句说了什么？")
        self.say("上句说了什么？")
        self.say("另一个无关话题")
        with self.assertRaises(ValueError):
            self.timeline.erase("mock", plan)
        fresh = self.timeline.preview("mock", 1)
        self.assertEqual(len(fresh.ids),3)
        with self.assertRaises(ValueError):
            self.timeline.erase("ollama",fresh)
        self.assertTrue(self.timeline.find("mock","纸船"))
        self.timeline.erase("mock",fresh)
        self.assertFalse(self.timeline.find("mock","纸船"))
        self.assertEqual([q for q,_,_ in self.chat.history()], ["另一个无关话题"])

    def test_protect_extraction_source(self):
        self.say("明天有面试")
        with self.assertRaisesRegex(ValueError,"forget"):
            self.timeline.preview("mock",1)
        self.assertTrue(self.timeline.find("mock","面试"))
