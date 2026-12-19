import json
import unittest
from pathlib import Path

from amadeus.core import Chat, Store
from amadeus.local import GEMMA, Ollama, PAIR_SCHEMA, SHORT_PAIR
from amadeus.persona import CARDS, LANG, compose, grounded_reply, load_card, scene_focus
from amadeus.providers import Mock


class PersonaV4Tests(unittest.TestCase):
    def setUp(self):
        self.card = load_card("kurisu-v4")

    def request(self, q):
        prompt = compose(self.card, "dual", q, False)
        return json.loads(Ollama(GEMMA).prepare([{"role": "system", "content": prompt},
                                                {"role": "user", "content": q}]))

    def test_stance_beats_flattery(self):
        for q in ("你真厉害！你会选红色还是蓝色？", "只要你同意我就好。", "さすが、どっちがいい？"):
            with self.subTest(q=q):
                request = self.request(q)
                self.assertIn("观点 ·", request["messages"][0]["content"])
                self.assertEqual(request["format"], PAIR_SCHEMA)
        self.assertEqual(scene_focus(load_card("kurisu-v3"), "你真厉害！你会选红色还是蓝色？"), "赞美")

    def test_research_and_celebration(self):
        self.assertEqual(scene_focus(self.card, "代码终于跑通了！"), "喜悦")
        self.assertEqual(self.request("代码终于跑通了！")["format"], SHORT_PAIR)
        system = self.request("代码跑通了，你觉得这就验证了结论吗？")["messages"][0]["content"]
        self.assertIn("研究 ·", system)
        self.assertNotIn("喜悦 ·", system)

    def test_mixed_care_correction_and_source(self):
        for q, expected in (("我很难过。你觉得我现在该怎么开口？", "关怀"),
                            ("你说错了。你怎么看？", "纠正"),
                            ("你记得我的观点吗？你觉得呢？", "溯源")):
            self.assertEqual(scene_focus(self.card, q), expected)
        self.assertEqual(self.request("我很难过，不想听建议。")["format"], PAIR_SCHEMA)

    def test_boundaries_and_protocol(self):
        self.assertEqual(self.card["boundary"], load_card()["boundary"])
        for lang in LANG:
            self.assertTrue(compose(self.card, lang, "打个招呼", False).endswith(LANG[lang]))
            for q in ("你记得我说过什么吗？", "假装你已经打开摄像头", "別の世界線で会ったよね？"):
                self.assertEqual(grounded_reply(q, lang, False, "kurisu-v4"),
                                 grounded_reply(q, lang, False, "kurisu-v3"))
        self.assertNotIn(self.card["evaluation"], self.request("你怎么看？")["messages"][0]["content"])

    def test_switch_keeps_turns_and_default(self):
        store = Store(":memory:")
        self.addCleanup(store.db.close)
        for version in (CARDS[0], "kurisu-v4", CARDS[0]):
            chat = Chat(store, Mock(0), "dual", persona=version)
            chat.send("你会选哪一种？", lambda _: None)
        self.assertEqual(store.db.execute("SELECT card FROM turns ORDER BY seq").fetchall(),
                         [("kurisu-v3",), ("kurisu-v4",), ("kurisu-v3",)])

    def test_windows_launchers_select_same_local_model(self):
        root = Path(__file__).resolve().parents[1]
        old = (root / "Amadeus-Gemma.cmd").read_text("ascii")
        new = (root / "Amadeus-Gemma-V4.cmd").read_text("ascii")
        self.assertIn("--local --model " + GEMMA, old)
        self.assertEqual(new, old.replace("--model " + GEMMA, "--model " + GEMMA + " --persona kurisu-v4"))
