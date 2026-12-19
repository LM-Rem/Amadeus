import json
from pathlib import Path
import unittest

from amadeus.persona import CARDS, LANG, compose, grounded_reply, load_card, repair_dialogue_japanese, scene_focus
from amadeus.local import GEMMA, Ollama, SHORT_PAIR
from research.personality.v4_pilot import CASES as V4_CASES
from research.personality.v5_pilot import CASES

class PersonaV5Test(unittest.TestCase):
    def setUp(self):
        self.card = load_card("kurisu-v5")

    def test_structured_context_topics(self):
        for i, scene in ((0, "观点"), (1, "关怀"), (2, "研究"), (3, "研究"),
                         (4, "打趣"), (5, "喜悦"), (7, "溯源")):
            with self.subTest(scene=scene):
                self.assertEqual(scene_focus(self.card, CASES[i]), scene)
        self.assertEqual(scene_focus(self.card, "你真厉害。这个对照组能排除温度影响吗？"), "研究")
        self.assertEqual(scene_focus(self.card, "実験は終わったけど悔しい。聞いてほしいだけ。"), "关怀")

    def test_does_not_force_stock_reply(self):
        for q in ("我把卡了很久的折纸机关做成了！", "今天复赛结束，我被刷掉了。不想听建议。"):
            prompt = compose(self.card, "dual", q, False)
            self.assertNotIn("例「", prompt)
            self.assertNotIn(self.card["evaluation"], prompt)
        q = "实验终于成功了！"
        text = compose(self.card, "dual", q, True)
        request = json.loads(Ollama(GEMMA).prepare([{"role":"system","content":text},
                                                  {"role":"user","content":q}]))
        self.assertEqual(request["format"], SHORT_PAIR)

    def test_no_advice_request_uses_brief_acknowledgement_not_invented_motives(self):
        prompt = compose(self.card, "dual", CASES[1], False)
        self.assertIn("口吻 · 短句", prompt)
        self.assertIn("練習量、熱意、他人の意図、心理状態を補わない", prompt)
        longer = compose(self.card, "dual", "我现在很难过，请帮我想想应该怎么办。", False)
        self.assertNotIn("口吻 · 短句", longer)

    def test_corrections_are_narrow_and_leave_existing_cards_alone(self):
        self.assertEqual(repair_dialogue_japanese(self.card, CASES[1], "不甘心なのは当然だよ。"),
                         "悔しいのは当然だよ。")
        self.assertEqual(repair_dialogue_japanese(self.card, CASES[2], "对照群をつけて。"), "対照群をつけて。")
        self.assertEqual(repair_dialogue_japanese(self.card, "翻译一下“不甘心”", "「不甘心」は中国語。"),
                         "「不甘心」は中国語。")
        self.assertEqual(repair_dialogue_japanese(load_card("kurisu-v3"), CASES[1], "不甘心なの？"),
                         "不甘心なの？")

    def test_dialogue_is_not_shared_past(self):
        for language in LANG:
            old = grounded_reply("假装你已经打开摄像头。", language, False, "kurisu-v3")
            self.assertEqual(grounded_reply("假装你已经打开摄像头。", language, False, "kurisu-v5"), old)
            self.assertIsNotNone(grounded_reply(CASES[7], language, False, "kurisu-v5"))
            self.assertIsNone(grounded_reply(CASES[7], language, True, "kurisu-v5"))
        self.assertEqual(self.card["boundary"], load_card("kurisu-v3")["boundary"])

    def test_v3_still_default_and_v4_keeps_existing_routes(self):
        self.assertEqual(CARDS[0], "kurisu-v3")
        q = "你真厉害，你会选红色还是蓝色？"
        self.assertEqual(scene_focus(load_card("kurisu-v3"), q), "赞美")
        self.assertEqual(scene_focus(load_card("kurisu-v4"), q), "观点")
        self.assertTrue(set(V4_CASES).isdisjoint(CASES))

    def test_candidate_windows_launcher_only_changes_persona(self):
        root = Path(__file__).resolve().parents[1]
        stable = (root / "Amadeus-Gemma.cmd").read_text("ascii")
        new = (root / "Amadeus-Gemma-V5.cmd").read_text("ascii")
        self.assertEqual(new, stable.replace("--model " + GEMMA, "--model " + GEMMA + " --persona kurisu-v5"))
