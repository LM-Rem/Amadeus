from contextlib import redirect_stdout
from datetime import datetime, date
from io import StringIO
import unittest

from amadeus.__main__ import memory_command
from amadeus.core import Chat, Store
from amadeus.extraction import ZONE
from amadeus.providers import Mock
from amadeus.review import bounds, review


class ReviewTest(unittest.TestCase):
    def setUp(self):
        self.store = Store(":memory:")
        self.addCleanup(self.store.db.close)
        self.memory = self.store.memory
        self.at = int(datetime(2027, 1, 1, tzinfo=ZONE).timestamp())
        self.chat = Chat(self.store, Mock(0), "dual", lambda: self.at)

    def say(self, text):
        self.assertEqual(self.chat.send(text, lambda _: None), "done")

    def read(self, *args):
        return review(self.memory, "mock", self.at, *args)

    def test_periods(self):
        self.assertEqual(bounds("month", date(2028, 2, 29)), (date(2028, 2, 1), date(2028, 3, 1)))
        self.assertEqual(bounds("week", date(2027, 1, 1)), (date(2026, 12, 28), date(2027, 1, 4)))
        self.assertEqual(bounds("year", date(2026, 12, 31)), (date(2026, 1, 1), date(2027, 1, 1)))
        for args in (("unknown",), ("month", "2027-02-29"), ("year", "9999-12-31")):
            with self.assertRaises(ValueError):
                self.read(*args)

    def test_cross_year_summary(self):
        self.at -= 1
        self.say("明天有面试")
        self.at += 1
        self.say("改到下周一")
        self.say("改到下周二")
        self.say("改到下周二")
        old, = self.read("month", "2026-12-31").topics
        self.assertIn("已有后续修订", old.summary)
        self.assertNotIn("待办", old.summary)
        self.assertNotIn("2027-01-05", old.summary)
        self.assertEqual(self.read("day").topics[0].revisions, (2, 3))
        topic, = self.read().topics
        self.assertEqual(topic.revisions, (1, 2, 3))
        self.assertIn("共 3 版", topic.summary)
        self.assertIn("待办", topic.summary)
        self.assertIn("下周一", self.memory.source("mock", topic.revisions[1]))
        self.at += 7 * 86400
        self.assertIn("已过期", self.read("year").topics[0].summary)

    def test_rebuild(self):
        self.say("明天有考试")
        self.say("考试取消了，因为设备维修")
        self.memory.put("mock", "称呼", "合成甲", self.at)
        self.memory.put("ollama", "称呼", "合成乙", self.at)
        self.memory.put("mock", "未来", "不显示", self.at + 1)
        result = self.read()
        self.assertIn("已取消", result.topics[1].summary)
        self.assertIn("设备维修", result.topics[1].summary)
        self.assertNotIn("合成乙", str(result))
        self.assertNotIn("不显示", str(result))
        self.memory.mute("mock", "考试", True)
        self.assertNotIn("考试", str(self.read()))
        self.assertNotIn("设备维修", str(self.read()))
        self.memory.mute("mock", "考试", False)
        self.assertEqual(result, self.read())
        self.memory.forget("mock", "考试")
        self.store.db.execute("REINDEX by_period")
        self.assertNotIn("考试", str(self.read()))
        self.store.clear("mock")
        self.assertFalse(self.read().topics)

    def test_missing_source(self):
        self.say("我喜欢咖啡")
        self.say("我戒咖啡了")
        with self.store.db:
            self.store.db.execute("UPDATE extraction SET source=NULL WHERE revision=2")
        topic, = self.read().topics
        self.assertEqual(topic.revisions, (1,))
        self.assertIn("已有后续修订", topic.summary)
        self.assertNotIn("已戒", topic.summary)

    def test_command(self):
        self.say("我喜欢红茶")
        before = self.store.db.total_changes
        with redirect_stdout(StringIO()) as out:
            memory_command(self.chat, "/review month 2027-01-01")
        self.assertIn("红茶", out.getvalue())
        self.chat.toggle_private()
        with redirect_stdout(StringIO()) as out:
            memory_command(self.chat, "/review")
        self.assertNotIn("红茶", out.getvalue())
        self.assertEqual(self.store.db.total_changes, before)
