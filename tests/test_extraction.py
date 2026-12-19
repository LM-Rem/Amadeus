import unittest
from datetime import datetime
from unittest.mock import patch

from amadeus.core import Store, Chat
from amadeus.providers import Mock
from amadeus.extraction import extract, ZONE


class AutomaticMemory(unittest.TestCase):
    def setUp(self):
        self.at = int(datetime(2026,12,31,23,59,tzinfo=ZONE).timestamp())
        self.store = Store(":memory:")
        self.addCleanup(self.store.db.close)
        self.mem = self.store.memory
        self.chat = Chat(self.store,Mock(0),"dual",lambda:self.at)

    def say(self, text):
        out = []
        self.chat.send(text,out.append)
        return "".join(out)

    def test_calendar(self):
        for text, day in [("我明天有面试","2027-01-01"), ("下周一有考试","2027-01-04"),
                          ("我星期四要开会","2026-12-31"), ("我的演讲定在2027-02-01","2027-02-01")]:
            self.assertEqual(extract(text,self.at).due,day)

    def test_abstain(self):
        for text in ("他喜欢咖啡","我喜欢咖啡吗？","假如我喜欢咖啡","我可能周五有面试",
                     "不要记住我喜欢红茶","我周五有面试吗","明天有体检",
                     "考试在2027-02-29","面试在本周一","取消了","改到周五","我的密码是123"):
            self.assertIsNone(extract(text,self.at),text)

    def test_short_correction_cancel(self):
        self.say("周五有面试")
        self.say("改到下周一了")
        self.assertEqual(self.chat.saved[1].due,"2027-01-04")
        self.say("取消了")
        self.assertIn("已取消",self.say("面接はいつ？"))
        self.assertEqual(len(self.mem.versions("mock","面试")),3)

    def test_stale_context(self):
        self.say("周五有面试")
        self.at += 601
        self.say("改到下周一")
        self.assertIsNone(self.chat.saved)
        self.say("下周一有考试")
        self.mem.forget("mock","考试")
        self.say("取消了")
        self.assertFalse(self.mem.versions("mock","考试"))

    def test_no_old_prompt_and_expiry(self):
        self.say("周五有面试")
        with patch.object(self.chat.provider,"prepare",wraps=self.chat.provider.prepare) as p:
            self.say("面试改到下周一")
            self.assertNotIn("周五",str(p.call_args))
            self.assertIn("2027-01-04",self.say("面接"))
            self.at += 7*86400
            self.say("面试")
            self.assertNotIn("2027-01-04",str(p.call_args))

    def test_repeat_then_forget(self):
        self.say("我喜欢喝咖啡")
        rev = self.chat.saved[0]
        self.assertIn("我喜欢喝咖啡", self.mem.source("mock",rev))
        self.assertIsNone(self.mem.source("deepseek",rev))
        self.say("我喜欢喝咖啡")
        self.assertEqual(len(self.mem.versions("mock")),1)
        self.assertIn("喜欢",self.say("我上一句说的什么？"))
        self.say("我不喝咖啡了")
        self.assertIn("不再饮用", self.say("珈琲"))
        self.mem.forget("mock","咖啡")
        self.assertIsNone(self.mem.source("mock",rev))
        self.assertFalse(self.chat.history())
        self.assertFalse(self.mem.versions("mock"))
        self.assertEqual(self.store.db.execute("SELECT count(*) FROM extraction").fetchone()[0],0)

    def test_skip_non_delivery(self):
        self.chat.toggle_private()
        self.say("我喜欢咖啡")
        self.chat.toggle_private()
        self.chat.send("明天有面试",lambda _: (_ for _ in ()).throw(KeyboardInterrupt()))
        self.mem.set_auto("mock",False)
        self.say("我喜欢红茶")
        self.assertFalse(self.mem.versions("mock"))
        self.assertTrue(self.mem.automatic("deepseek"))

    def test_transaction_failure(self):
        with patch.object(self.mem,"consolidate",side_effect=RuntimeError):
            with self.assertRaises(RuntimeError):
                self.say("我喜欢咖啡")
        self.assertFalse(self.mem.versions("mock"))
        self.assertEqual(self.chat.history()[0][2],"pending")
