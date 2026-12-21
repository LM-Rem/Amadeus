"""Frozen lexical and hybrid ranking output from the pre-#19 source."""
from collections import Counter
import math
import unittest
from unittest.mock import patch
from amadeus import extraction,retrieval
from amadeus.cognition import Fact
from amadeus.core import Chat, Store
from amadeus.providers import Mock

NOW = 1800000000
DAY = 86400
DUE = "2027-01-16"
ROWS = (
    Fact(1, "面试-月光", "合成同名日期", NOW, DUE),
    Fact(2, "面试-星河", "合成其他日期", NOW, DUE),
    Fact(3, "面试", "合成未命名日期", NOW, DUE),
    Fact(4, "远岸", "合成自然行程", NOW),
    Fact(5, "旧岸", "更早的旅行偏好", NOW-120*DAY),
    Fact(6, "茶", "一种饮料", NOW),
    Fact(7, "红茶", "另一项饮料", NOW),
    Fact(8, "称呼", "合成名字", NOW),
    Fact(9, "面试-月光", "合成重复键参照", NOW, DUE),
    Fact(10, "咖啡", "合成最近复核", NOW),
)
CASES = (
    ("月光面接はいつ", {1:.8,2:.92,3:.9,9:.8}, {2}, False),
    ("面接はいつ", {}, {2}, False),
    ("紅茶について", {}, set(), False),
    ("ＣＯＦＦＥＥ", {}, set(), False),
    ("どこへ出かけよう", {4:.65,5:.65}, set(), False),
    ("おはよう", {}, set(), True),
)
def signature(hits):
    return tuple((hit.fact.revision, hit.reason, hit.score.hex(),
                  hit.similarity.hex() if isinstance(hit.similarity, float) else hit.similarity)
                 for hit in hits)

BASELINE = (
    ((9, "主题", "0x1.bae147ae147aep+1", "0x1.999999999999ap-1"),
     (1, "主题", "0x1.bae147ae147aep+1", "0x1.999999999999ap-1")),
    ((2, "别名或类别·重要", "0x1.2e147ae147ae2p+1", 0),
     (9, "别名或类别", "0x1.170a3d70a3d71p+1", 0),
     (1, "别名或类别", "0x1.170a3d70a3d71p+1", 0),
     (3, "别名或类别", "0x1.170a3d70a3d71p+1", 0)),
    ((7, "别名或类别", "0x1.170a3d70a3d71p+1", 0),),
    ((10, "别名或类别", "0x1.170a3d70a3d71p+1", 0),),
    ((4, "语义", "0x1.a147ae147ae14p-2", "0x1.4cccccccccccdp-1"),),
    ((8, "交流配置", "0x1.4b851eb851eb8p+2", 0),),
)


class RankEventParts(unittest.TestCase):
    @staticmethod
    def choose(case):
        query, similarities, pins, profile = case
        return retrieval.rank(ROWS, query, NOW, pins, similarities, profile=profile)

    def test_exact_legacy_rows_and_scores(self):
        originals = {f.revision: f for f in ROWS}
        for case, expected in zip(CASES, BASELINE, strict=True):
            with self.subTest(question=case[0]):
                hits = self.choose(case)
                self.assertEqual(signature(hits), expected)
                self.assertTrue(all(hit.fact is originals[hit.fact.revision] for hit in hits))

    def test_only_rank_reuses_the_same_key_within_a_request(self):
        expected_keys = Counter({f.key: 1 for f in ROWS})
        parser = extraction.event_parts
        for case, matcher_count in zip(CASES, (8, 13, 13, 13, 13, 13), strict=True):
            with self.subTest(question=case[0]), \
                 patch.object(retrieval, "event_parts", wraps=parser) as rank_parser, \
                 patch.object(extraction, "event_parts", wraps=parser) as matcher_parser:
                self.choose(case)
                self.assertEqual(Counter(call.args[0] for call in rank_parser.call_args_list), expected_keys)
                self.assertEqual(matcher_parser.call_count, matcher_count)

    def test_scope_pause_expiry_and_withdrawal_still_bound_full_search(self):
        store = Store(":memory:")
        self.addCleanup(store.db.close)
        memory = store.memory
        for moment, text in ((NOW-7*DAY, "明天有面试"), (NOW, "后天有「月光」面试")):
            chat = Chat(store, Mock(0), clock=lambda: moment)
            self.assertEqual(chat.send(text, lambda _: None), "done")
            self.assertIsNotNone(chat.saved)
        active = memory.versions("mock", "面试-月光")[0].revision
        expired = memory.versions("mock", "面试")[0].revision
        semantic = memory.put("mock", "远山", "可用的合成记录", NOW)
        muted = memory.put("mock", "北辰", "暂停合成源", NOW)
        memory.mute("mock", "北辰", True)
        foreign = memory.put("ollama", "远山", "外部范围源", NOW)
        seen = []
        query = "月光面接はいつ"

        def encoder(texts):
            seen.extend(texts)
            return [[1., 0.] if text == query else
                    [.65, math.sqrt(1-.65**2)] if text.startswith("远山：") else [0., 1.]
                    for text in texts]

        memory.dense = retrieval.Dense(encoder)
        result = memory.search("mock", query, NOW)
        self.assertEqual([(hit.fact.revision, hit.reason) for hit in result],
                         [(active, "主题"), (semantic, "语义")])
        self.assertIn("后天有「月光」面试", memory.source("mock", active))
        self.assertTrue({expired, muted, foreign}.isdisjoint(memory.dense.cache))
        self.assertFalse(any("外部范围源" in row or "暂停合成源" in row for row in seen))
        self.assertEqual(memory.forget("mock", "远山"), 1)
        self.assertEqual([hit.fact.revision for hit in memory.search("mock", query, NOW)], [active])


if __name__ == "__main__":
    unittest.main()
