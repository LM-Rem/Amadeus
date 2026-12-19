import unittest
from research.personality.score import score


class PilotScoreTest(unittest.TestCase):
    def setUp(self):
        self.data = {"order": [0, 1]*4, "cases": [{"answers": ["甲", "乙"]} for _ in range(8)]}

    def test_assignment_and_partial(self):
        result = score(self.data, ["1Ａ", "2b", "3相当", "4都不喜欢", "5B", "6A"])
        self.assertEqual(result, {"kurisu-v1":2, "kurisu-v2":2, "相当":1, "都不喜欢":1, "未评":2})

    def test_invalid(self):
        self.data["cases"][0]["answers"][1] = "〔本轮未交付〕错误"
        self.assertEqual(score(self.data, ["1A"]), {"无效":1, "未评":7})
        for votes in (["1A", "1B"], ["0A"], ["9B"], ["1C"]):
            with self.assertRaises(ValueError):
                score(self.data, votes)
        self.data["order"] = [0]*8
        with self.assertRaises(ValueError):
            score(self.data, ["1A"])
