"""Single-reader synthetic P3 assay, not an M2 release benchmark.

Run from checkout: python -I -B -X utf8 research/memory/local_scope20.py
This script has no model, path, URL, or size options. Stores live only in RAM.
"""
from contextlib import closing
from hashlib import sha256
import json
from math import ceil
from pathlib import Path
import platform
import sqlite3
import sys
from time import perf_counter
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
FACT_DISTRACTORS = 11000
TEXT_EVENTS = 1000
WARM = 30
PINS = {
    "research/memory/hybrid_scale.py":
        "b9f9825906e4aede7dd0877a68cba737725f3a0e86a806da78234ffe5e53edbf",
    "research/retrieval/project_recall.py":
        "96e6b87e7b3d392680119b9a5fe7f2c40671db3437a04a8ff99ba42a0703c03b",
}
FOIL_VALUES = ("现在对", "对咖啡", "咖啡的", "啡的看", "看法是", "是什么")


def ensure(ok, hint):
    if not ok:
        raise AssertionError(hint)


def summary(values):
    timings = sorted(values)
    def q(f):
        return round(timings[ceil(len(timings)*f)-1], 3)
    return {"n": len(timings), "p50_ms": q(.5), "p95_ms": q(.95), "p99_ms": q(.99)}


def run():
    ensure(sys.flags.isolated and sys.dont_write_bytecode, "Use the documented flags")
    for rel, want in PINS.items():
        ensure(sha256((ROOT/rel).read_bytes()).hexdigest() == want, rel+" changed")
    sys.path.insert(0, str(ROOT))
    from amadeus.core import Chat, Store
    from amadeus.extraction import day_at
    from amadeus.providers import Mock
    from amadeus.retrieval import Dense
    from research.memory import hybrid_scale as h
    from research.retrieval import project_recall as timeline

    report = {"scope": "synthetic local only", "python": platform.python_version(),
              "sqlite": sqlite3.sqlite_version, "embedding_dim": h.WIDTH,
              "fixture_pins": PINS, "phases": {}}
    phases = report["phases"]
    start = perf_counter()
    store = Store(":memory:")
    with closing(store.db) as db:
        ensure(db.execute("PRAGMA database_list").fetchone()[2] == "", "not RAM SQLite")
        step = timeline.populate(db, TEXT_EVENTS)
        ids, source_id, aged = h.fixture(store, FACT_DISTRACTORS, 1)
        scope, now, mem = "mock", h.NOW, store.memory
        # Preserve the pinned synthetic encoder unchanged. Give its noise
        # documents slightly varied short-note contents, rather than clones.
        with db:
            db.executemany("UPDATE facts SET value=? WHERE scope=? AND name=?",
                           ((f"第{i:05}份自编观察，记录纸面纹理和手边工具。另列两次对照作法，不做真实结论。"
                             if i%2 else f"資料番号{i:05}。紙の面と道具の違いを比べた予備メモ。まだ結論は出していない。",
                             scope, f"谱号{i:05}") for i in range(FACT_DISTRACTORS)))
        extra = tuple(mem.put(scope, f"札记候选{i}", value, now)
                      for i, value in enumerate(FOIL_VALUES))
        past = Chat(store, Mock(0), clock=lambda: now-7*h.DAY)
        ensure(past.send("明天有面试", lambda _: None) == "done" and past.saved, "expired source")
        expired, plan = past.saved
        ensure(plan.due < day_at(now).isoformat() and not mem.agenda(scope,now), "expired agenda")
        report["initial_counts"] = {
            "fact_versions_all_scopes": db.execute("SELECT count(*) FROM facts").fetchone()[0],
            "ordinary_turns_all_scopes": db.execute("SELECT count(*) FROM turns").fetchone()[0],
        }
        all_eligible = FACT_DISTRACTORS + 2 + len(extra)
        enc = h.StubEncoder()
        mem.dense = Dense(enc)

        def search(query, expected, label):
            begin = perf_counter()
            rows = [(hit.fact.revision, hit.fact.origin, hit.reason, mem.source(scope, hit.fact.revision))
                    for hit in mem.search(scope, query, now)]
            elapsed = (perf_counter()-begin)*1000
            ensure([x[0] for x in rows] == list(expected), (label, rows, expected))
            ensure(all(text and "异库" not in text and "禁投" not in text
                       for _, _, _, text in rows) and not mem.warning, (label,"source boundary"))
            if ids[-1] in expected:
                row = rows[0]
                ensure(row[1] == "auto" and h.NEW_Q in row[3], (label,"exact source text"))
                ensure(row[2] == ("主题" if query == h.EXACT else "语义"), (label,"rank kind"))
            return elapsed

        first_expected = (ids[-1],)
        mixed_expected = (ids[-1], *reversed(extra[-4:]))
        no_target = tuple(reversed(extra[-5:]))
        cold = search(h.PARAPHRASE, first_expected, "cold")
        ensure(enc.docs == all_eligible and aged in mem.dense.cache and expired not in mem.dense.cache,
               ("candidate census", enc.docs,all_eligible))
        ensure(db.execute("SELECT source FROM extraction WHERE revision=?", (ids[-1],)).fetchone()
               == (source_id,), "independent source identifier")
        phases["hybrid_first_cache_empty"] = {"n": 1, "ms": round(cold,3), "encoded": enc.docs}
        warm_cases = ((h.PARAPHRASE, first_expected, "semantic"),
                      (h.EXACT, mixed_expected, "keyword_top5"), (h.EMPTY, (), "no_evidence"))
        warm = [search(*warm_cases[i%3]) for i in range(WARM)]
        ensure(enc.docs == all_eligible and enc.queries == WARM+1, "warm docs re-encoded")
        phases["hybrid_warm_mixed"] = summary(warm)
        phases["hybrid_warm_by_case"] = {case[2]: summary(warm[i::3]) for i,case in enumerate(warm_cases)}

        def after_mutation(label, mutate, query, expected, encoded):
            before = enc.docs
            mutate()
            value = search(query, expected, label)
            ensure(enc.docs-before == encoded, (label,enc.docs-before,encoded))
            phases[label] = {"n": 1, "ms": round(value,3), "encoded": encoded}

        after_mutation("hybrid_after_unrelated_edit",
                       lambda: mem.put(scope, "谱号00000", "自编旁支核对说明已更正", now),
                       h.EXACT,mixed_expected,all_eligible)
        after_mutation("hybrid_after_pause", lambda: mem.mute(scope,"咖啡",True),
                       h.EXACT,no_target,all_eligible-1)
        search(h.PARAPHRASE, (), "no paused semantic hit")
        ensure(mem.source(scope,ids[-1]) and store.timeline.find(scope,h.NEW_Q), "paused manual raw lost")
        after_mutation("hybrid_after_resume", lambda: mem.mute(scope,"咖啡",False),
                       h.PARAPHRASE,first_expected,all_eligible)
        after_mutation("hybrid_after_withdrawal",lambda: ensure(mem.forget(scope,"咖啡")==2,"withdraw both"),
                       h.PARAPHRASE,(),all_eligible-1)
        search(h.EXACT,no_target,"withdrawn keyword boundary")
        ensure(not db.execute("SELECT 1 FROM extraction WHERE revision IN (?,?)",ids).fetchone()
               and not set(ids).intersection(mem.dense.cache) and not store.timeline.find(scope,h.NEW_Q),
               "withdrawal remains visible")
        report["warm_eligible_facts"] = all_eligible
        report["within_scope_retrieval_assertions"] = enc.queries

        mem.dense = None
        chat = Chat(store, Mock(0), "dual", clock=lambda: now)
        # The earlier manual source lookup builds the search index. Rebuild it
        # explicitly here and report that cost separately from warm retrieval.
        build = perf_counter()
        store.timeline.build()
        phases["named_rebuild_s"] = round(perf_counter()-build, 3)
        with patch.object(chat.provider,"prepare",side_effect=AssertionError("readonly recall called provider")):
            before = db.total_changes
            phases["named_warm_source_query"] = summary([timeline.check(chat,i,step) for i in range(WARM)])
            ensure(db.total_changes == before,"structured query not readonly")
            mem.put(scope,"星轨013号","合成定位",now)
            mem.mute(scope,"星轨013号",True)
            out=[]
            query = "上次星轨013号做到哪了？"
            ensure(chat.send(query,out.append)=="done" and not chat.recollection.sources,
                   ("named mute",out))
            ensure(store.timeline.find(scope, "我完成了星轨013号"),"named manual raw lost")
            mem.mute(scope,"星轨013号",False)
            timeline.check(chat,13,step)

        report["asserted"] = ["exact timeline source", "deterministic 5-item order", "latest revision",
                              "read-only structured recall", "paused and restored scope",
                              "expired agenda omitted", "withdrawn source not re-surfaced",
                              "manual paused source still visible"]
    report["wall_s"] = round(perf_counter()-start,3)
    return report


if __name__ == "__main__":
    # Fail closed if anything accidentally falls back to the real local service.
    with patch("socket.create_connection", side_effect=AssertionError("no network during assay")):
        print(json.dumps(run(),ensure_ascii=False,indent=2),flush=True)
