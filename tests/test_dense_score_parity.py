"""Regression guard for the optional local dense scorer; no real encoder."""
import math
import random
import struct
import unittest
from types import SimpleNamespace

from amadeus.core import Store
from amadeus.retrieval import Dense


class DenseParityTests(unittest.TestCase):
    def test_legacy_bits_and_order_across_thresholds(self):
        rng = random.Random(62)
        q = [1., 1., -1., .125] + [rng.uniform(-1, 1) for _ in range(60)]
        vectors = [[rng.uniform(-1, 1) for _ in q] for _ in range(16)]
        vectors.extend([[v, math.sqrt(1 - v*v)] + [0.] * 62
                        for t in (.52, .65, .68)
                        for v in (math.nextafter(t, 0.), t, math.nextafter(t, 1.))])
        vectors += [[1., 2. ** -48, 1., -0.] + [0.] * 60, vectors[0][:], [-0.] * 64]
        facts = [SimpleNamespace(revision=700-i, key=str(i), value="item")
                 for i in range(len(vectors))]
        table = {f"{f.key}：item": v for f, v in zip(facts, vectors)}
        scorer = Dense(lambda batch: [table[t] for t in batch])
        for query in (q, [1.] + [0.] * 63):
            table["test query"] = query
            scores = scorer.scores(facts, "test query")
            self.assertEqual(list(scores), [f.revision for f in facts])
            for f, v in zip(facts, vectors):
                expected = sum(a*b for a, b in zip(query, v))
                self.assertEqual(struct.pack(">d", scores[f.revision]), struct.pack(">d", expected))

    def test_same_score_top_five_and_boundaries_after_rebuild(self):
        store = Store(":memory:")
        self.addCleanup(store.db.close)
        memory = store.memory
        keys = ["合成锚" + str(i) for i in range(7)]
        now = 1800000000
        for key in keys:
            memory.put("mock", key, "普通资料", now)
        memory.put("ollama", keys[0], "异域哨兵", now)
        memory.mark("mock", keys[0], True)
        memory.mute("mock", keys[-1], True)
        revisions = [memory.versions("mock", key)[0].revision for key in keys]
        observed = []
        def encode(batch):
            observed.extend(batch)
            return [[1., 0.] for _ in batch]
        def hits():
            return [h.fact.revision for h in memory.search("mock", "另一类资料吗", now)]
        memory.dense = Dense(encode)
        self.assertEqual(hits(), [revisions[0], *revisions[5:1:-1]])
        self.assertEqual(memory.forget("mock", keys[0]), 1)
        self.assertFalse(memory.dense.cache)
        self.assertEqual(hits(), revisions[5:0:-1])
        self.assertNotIn(revisions[-1], memory.dense.cache)
        self.assertFalse(any("异域哨兵" in t or keys[-1] in t for t in observed))
