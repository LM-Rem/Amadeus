"""Bounded offline probe: production hybrid fact retrieval, not embedding quality/M2.

Run from repository root: python -B -X utf8 -m research.memory.hybrid_scale
No paths/URLs accepted. Only synthetic SQLite in RAM. Vectors are shared fixed
1024-tuples: production dot products run at full width; do not infer model RAM.
"""
from contextlib import closing
import json
import math
import platform
import sqlite3
from time import perf_counter

from amadeus.core import Chat, Store
from amadeus.providers import Mock
from amadeus.retrieval import Dense

NOW = 1_900_000_000
DAY = 86_400
OLD_Q = "我喜欢喝咖啡"
NEW_Q = "我已经戒掉咖啡了"
PARAPHRASE = "这杯饮品我最近还喝吗"
EXACT = "现在对咖啡的看法是什么"
EMPTY = "有没有引力波手稿"
SHAPES = ((256, 1), (256, 8), (2048, 1))
REPEATS = 20
WIDTH = 1024


def require(condition, message):
    if not condition:
        raise AssertionError(message)


def vec(x, y, z):
    return (x, y, z) + (0.0,) * (WIDTH - 3)


class StubEncoder:
    # Deliberately assign equal semantics to one recent and one very old item.
    # Only this synthetic encoder supplies a stable, explicit generation.
    cache_identity = "fixture-1024-v1"
    semantic = vec(.65, math.sqrt(1 - .65 ** 2), 0)
    noise = vec(0, 1, 0)
    query = vec(1, 0, 0)
    unrelated = vec(0, 0, 1)

    def __init__(self):
        self.docs = self.batches = 0
        self.queries = 0

    def __call__(self, texts):
        if len(texts) == 1 and texts[0] in (EXACT, PARAPHRASE, EMPTY):
            self.queries += 1
            return [self.query if texts[0] == PARAPHRASE else self.unrelated]
        self.batches += 1
        self.docs += len(texts)
        out = []
        for text in texts:
            require("：" in text and not any(x in text for x in
                    ("咖啡：喜欢", "禁投", "异库", "过时噪声")), "ineligible doc encoded")
            out.append(self.semantic if text in ("咖啡：已戒咖啡", "旧纸片：相近含义") else self.noise)
        return out


def fixture(store, noise_keys, versions):
    db, mem = store.db, store.memory
    chat = Chat(store, Mock(0), clock=lambda: NOW)
    ids = []
    for text in (OLD_Q, NEW_Q):
        require(chat.send(text, lambda _: None) == "done" and chat.saved, "target extraction")
        ids.append(chat.saved[0])
    # Independent oracle for the evidence anchor: actual user/source turn, not search output.
    source = db.execute("SELECT id FROM turns WHERE question=? AND status='done'", (NEW_Q,)).fetchall()
    require(len(source) == 1, "synthetic turn missing")
    old_note = mem.put("mock", "旧纸片", "相近含义", NOW - 150 * DAY)
    mem.put("mock", "藏青色", "禁投", NOW)
    mem.mute("mock", "藏青色", True)
    mem.put("outside", "咖啡", "异库", NOW)
    # Fill only distractors in one transaction, bypassing writes to avoid measuring seeding.
    with db:
        db.executemany("INSERT INTO facts(scope,name,value,recorded) VALUES('mock',?,?,?)",
                       ((f"谱号{i:05}", "普通资料" if v == versions - 1 else f"过时噪声{v}",
                         NOW - (versions - v) * DAY)
                        for v in range(versions) for i in range(noise_keys)))
    return ids, source[0][0], old_note


def measure(noise_keys, versions):
    store = Store(":memory:")
    with closing(store.db) as db:
        ids, source, old_note = fixture(store, noise_keys, versions)
        mem = store.memory
        fact_rows = db.execute("SELECT count(*) FROM facts").fetchone()[0]
        enc = StubEncoder()
        mem.dense = Dense(enc)
        observed = {}
        cases = 0

        def run(query, wanted, reason, n, name):
            nonlocal cases
            docs, batches, queries = enc.docs, enc.batches, enc.queries
            times = []
            for _ in range(n):
                start = perf_counter()
                hits = mem.search("mock", query, NOW)
                times.append((perf_counter() - start) * 1000)
                got = [(h.fact.revision, h.fact.key, h.fact.value, h.fact.origin, h.reason)
                       for h in hits]
                expected = [(ids[-1], "咖啡", "已戒咖啡", "auto", reason)] if wanted else []
                require(got == expected, (name, got, expected))
                if wanted:
                    row = db.execute("SELECT x.source,t.question,t.status FROM extraction x "
                                     "JOIN turns t ON t.id=x.source WHERE x.revision=?",
                                     (hits[0].fact.revision,)).fetchone()
                    require(row == (source, NEW_Q, "done"), (name, "source mismatch"))
                require(not mem.warning, "silent hybrid fallback")
                cases += 1
            times.sort()
            def quantile(f):
                return round(times[math.ceil(len(times) * f) - 1], 2)
            require(enc.queries - queries == n, "missing query embedding")
            observed[name] = {"n": n, **({"p50_ms": quantile(.50), "p95_ms": quantile(.95)}
                                           if n > 1 else {"single_ms": quantile(.50)}),
                              "docs_encoded": enc.docs - docs, "batches": enc.batches - batches}
            return enc.docs - docs

        cold = run(PARAPHRASE, True, "语义", 1, "first_cache_empty")
        require(cold == noise_keys + 2 and old_note in mem.dense.cache, "candidate census")
        run(EXACT, True, "主题", 1, "keyword_control")
        run(EMPTY, False, "", 1, "no_evidence_control")
        require(run(PARAPHRASE, True, "语义", REPEATS, "warm") == 0, "unchanged cache rebuilt")
        # Single unrelated edit versus a target forget, both on real public APIs.
        mem.put("mock", "谱号00000", "普通资料已更新", NOW)
        run(PARAPHRASE, True, "语义", 1, "after_one_unrelated_edit")
        require(mem.forget("mock", "咖啡") == 2, "both target versions must be withdrawn")
        require(not any(i in mem.dense.cache for i in ids), "erased target in cache")
        run(PARAPHRASE, False, "", 1, "after_target_forget")
        run(EXACT, False, "", 1, "withdrawn_keyword_control")
        require(not db.execute("SELECT 1 FROM extraction WHERE revision IN (?,?)", ids).fetchone(),
                "erased target extraction still linked")
        return {"distractor_keys": noise_keys, "versions_per_distractor": versions,
                "all_scopes_fact_rows_initial": fact_rows, "eligible_initial": cold,
                "checked_queries": cases, "observations": observed}


def main():
    print(json.dumps({"python": platform.python_version(), "sqlite": sqlite3.sqlite_version,
                      "vector_width": WIDTH, "warm_n": REPEATS, "distance": "dot",
                      "profiles": [measure(k, v) for k, v in SHAPES]},
                     ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
