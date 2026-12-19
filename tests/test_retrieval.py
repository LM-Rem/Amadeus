import unittest
from unittest.mock import patch
from amadeus.core import Chat, Refused, Store
from amadeus.providers import Mock
from amadeus.retrieval import Dense, Unavailable


class RetrievalTests(unittest.TestCase):
    def setUp(self):
        self.store = Store(":memory:")
        self.addCleanup(self.store.db.close)
        self.mem = self.store.memory
        self.now = 1800000000
        self.chat = Chat(self.store,Mock(0),clock=lambda:self.now)

    def say(self, text):
        out = []
        self.chat.send(text,out.append)
        return "".join(out)

    def test_labeled_events(self):
        self.say("明天有「星河」面试")
        self.say("后天有「月光」面试")
        reply = self.say("面接はいつ")
        self.assertIn("星河",reply)
        self.assertIn("月光",reply)
        with self.assertRaises(Refused):
            self.say("面试取消了")
        self.say("「星河」面试改到下周三")
        self.assertEqual(len(self.mem.versions("mock","面试-星河")),2)
        self.assertNotIn("星河",self.say("月光面试什么时候"))
        self.mem.forget("mock","面试-星河")
        self.assertIn("月光",self.say("面试何时"))

    def test_unlabeled_collision(self):
        self.say("明天有面试")
        with self.assertRaises(Refused):
            self.say("后天有面试")
        self.assertEqual(len(self.mem.versions("mock")),1)

    def test_muted_recall_and_history(self):
        self.say("明天有「星河」面试")
        self.mem.mark("mock","面试-星河", True)
        self.mem.mute("mock","面试-星河",True)
        self.say("改到下周一")
        self.assertIsNone(self.chat.saved)
        self.assertNotIn("星河", self.say("上一句说了什么"))
        self.say("「星河」面试改到下周一")
        self.assertEqual(len(self.mem.versions("mock","面试-星河")),2)
        self.assertFalse(self.mem.search("mock","面试"))
        self.assertNotIn("星河", str(self.mem.context("mock")))
        self.mem.mute("mock","面试-星河",False)
        self.assertIn("星河", self.say("面试是哪天"))
        self.mem.mute("mock","面试-星河",True)
        self.mem.forget("mock","面试-星河")
        self.assertFalse(self.mem.hidden("mock"))

    def test_mute_before_vector_and_profile(self):
        self.mem.put("mock","称呼","小青",self.now)
        self.mem.put("mock","城市","合成地点",self.now)
        self.mem.put("ollama","城市","另一地点",self.now)
        self.say("你好")
        self.mem.mute("mock","称呼",True)
        self.mem.mute("mock","城市",True)
        self.mem.dense = Dense(lambda _: self.fail("muted data sent for embedding"))
        self.assertNotIn("小青",self.say("你好"))
        self.assertFalse(self.mem.recall("mock","城市"))
        self.assertFalse(self.mem.hidden("ollama"))

    def test_fade_and_pin(self):
        self.mem.put("mock","运动","游泳",self.now)
        self.mem.dense = Dense(lambda batch: [[1.,0.] if "运动" in t else [.65,.7599342] for t in batch])
        self.assertTrue(self.mem.search("mock","爱好",self.now))
        later = self.now + 120*86400
        self.assertFalse(self.mem.search("mock","爱好",later))
        self.assertTrue(self.mem.search("mock","运动",later))
        self.mem.mark("mock","运动",True)
        self.assertTrue(self.mem.search("mock","爱好",later))
        self.mem.mark("mock","运动",False)
        self.assertFalse(self.mem.search("mock","爱好",later))

    def test_cache_lifecycle_and_privacy(self):
        calls = []
        def encoder(texts):
            calls.extend(texts)
            return [[1.,0.] for _ in texts]
        self.mem.dense = Dense(encoder)
        old = self.mem.put("mock","旅行","东京",self.now)
        self.mem.put("deepseek","旅行","大阪",self.now)
        self.say("去哪里")
        self.assertIn(old,self.mem.dense.cache)
        self.mem.put("mock","旅行","京都",self.now)
        self.assertIn("京都",self.say("去哪里"))
        self.assertNotIn(old,self.mem.dense.cache)
        self.chat.toggle_private()
        self.say("private")
        self.assertNotIn("private",calls)
        self.assertNotIn("大阪",str(calls))
        self.mem.forget("mock","旅行")
        self.assertFalse(self.mem.dense.cache)

    def test_fallback(self):
        self.mem.put("mock","旅行","京都",self.now)
        self.mem.enable_dense(True)
        with patch.object(self.mem.dense,"scores",side_effect=Unavailable("offline")):
            self.assertIn("京都",self.say("旅行"))
        self.assertIsNone(self.mem.dense)
        self.assertIn("offline",self.mem.warning)
