"""Mock-only bakeoff: fixed local embedding generation or no cache promotion.

Run: python -B -X utf8 -m research.memory.pinned_embedding_proof
No CLI, I/O transport, file-backed DB, or product registration. The extra
execution record is from the fixture, not a field of Ollama's HTTP response.
"""
from collections import namedtuple
from contextlib import closing
from dataclasses import dataclass, replace
import math
import re
from types import SimpleNamespace
import unittest

from amadeus.core import Chat, Store
from amadeus.extraction import day_at
from amadeus.providers import Mock
from amadeus.retrieval import PROFILE, Unavailable

NOW = 1_900_000_000
DAY = 86_400
A = "sha256-" + "a" * 64
B = "sha256-" + "b" * 64
QUERY = "这杯饮品我最近还喝吗"
OLD = "我喜欢喝咖啡"
NEW = "我已经戒掉咖啡了"


@dataclass(frozen=True)
class Generation:
    artifact: str = A
    service_build: str = "reviewed fixture for v0.40.24"
    runtime: str = "fixture-llamacpp-cpu-1"
    options: tuple = (("num_batch", 64), ("num_ctx", 2048), ("num_gpu", 0))
    native_width: int = 4  # Simulates native width, not real Qwen's width.
    policy: tuple = ("raw-query", "key：value", "no-truncate", "native-width", "hypot-v1")
    local: bool = True


TARGET = Generation()
Reply = namedtuple("Reply", "status body executed")


def vectors(texts):
    return [[1., 0., 0., 0.] if t == QUERY else [.65, math.sqrt(1-.65**2), 0., 0.]
            if t == "咖啡：已戒咖啡" else [0., 1., 0., 0.] for t in texts]


class FakeEngine:
    def __init__(self):
        self.calls = []
        self.metadata = TARGET  # Two snapshots may both say A.
        self.actual = TARGET    # Independent fixture execution witness.
        self.transform = lambda reply, request: reply

    def embed(self, request):
        self.calls.append(request)
        # API-style echo is deliberately copied from request, not self.actual.
        wire = {"model": request["model"], "embeddings": vectors(request["input"])}
        return self.transform(Reply(200, wire, self.actual), request)

    def document_count(self):
        return sum(len(call["input"]) for call in self.calls if call["input"] != [QUERY])


def checked_vectors(reply, expected, count):
    if reply.status != 200 or reply.executed != expected:
        raise Unavailable("实际执行代际无独立证明")
    rows = reply.body.get("embeddings") if isinstance(reply.body, dict) else None
    if not isinstance(rows, list) or len(rows) != count:
        raise Unavailable("向量数量不符")
    normalized = []
    for row in rows:
        try:
            if (not isinstance(row, list) or len(row) != expected.native_width
                    or any(type(n) not in (float, int) or not math.isfinite(n) for n in row)):
                raise Unavailable("向量形状或数字无效")
            length = math.hypot(*row)
            if not length or not math.isfinite(length):
                raise Unavailable("向量长度无效")
        except OverflowError as exc:
            raise Unavailable("向量数字超界") from exc
        normalized.append(tuple(n / length for n in row))
    return normalized


class Proof:
    """One owned mock, in-memory DB, explicit synthetic scope, and timestamp."""
    def __init__(self, memory, engine, generation=TARGET, reuse=True):
        if type(engine) is not FakeEngine or memory.db.execute("PRAGMA database_list").fetchone()[2]:
            raise TypeError("仅内存数据库和固定研究夹具")
        self.memory, self.engine, self.generation = memory, engine, generation
        self.cache, self.reuse, self.error = {}, reuse, ""
        self.adapter = SimpleNamespace(scores=self.scores, cache=self.cache)

    def candidates(self):
        """Independent recheck after encoding; Memory.search does first projection."""
        mem = self.memory
        hidden, day = mem.hidden("mock"), day_at(NOW).isoformat()
        return [(f.revision, f.key, f.value) for f in mem.versions("mock")
                if f.key not in hidden and f.key not in PROFILE and f.value != "已取消"
                and not (f.due and f.due < day)]

    def encode(self, gen, texts):
        req = {"model": gen.artifact, "input": list(texts), "truncate": False,
               "options": dict(gen.options)}
        return checked_vectors(self.engine.embed(req), gen, len(texts))

    def scores(self, facts, query):
        try:
            gen = self.generation
            if (not re.fullmatch(r"sha256-[0-9a-f]{64}", gen.artifact)
                    or gen != TARGET or gen != self.engine.metadata
                    or self.memory.db.in_transaction):
                raise Unavailable("非固定本机模型或事实未提交")
            identity = [(f.revision, f.key, f.value) for f in facts]
            staged = {key: self.cache[key] for key in identity if self.reuse and key in self.cache}
            missing = [key for key in identity if key not in staged]
            for i in range(0, len(missing), 16):
                batch = missing[i:i+16]
                rows = self.encode(gen, [f"{key}：{value}" for _, key, value in batch])
                staged.update(zip(batch, rows, strict=True))
            q, = self.encode(gen, [query])
            if (self.generation != gen or self.engine.metadata != gen or self.memory.db.in_transaction
                    or identity != self.candidates()):
                raise Unavailable("范围或事实快照已变化")
            sims = {rev: sum(x*y for x, y in zip(q, staged[rev, key, value], strict=True))
                    for rev, key, value in identity}
        except Unavailable as exc:
            self.cache.clear()
            self.error = str(exc)
            raise  # Memory.search handles unavailable as a safe keyword fallback.
        self.cache.clear()
        self.cache.update(staged)
        return sims

    def search(self, scope="mock", private=False):
        self.error = ""
        if private or scope != "mock":
            return None  # Proof is never attached to a private or foreign request.
        if self.memory.dense is not None:
            raise AssertionError("must only attach to this isolated memory")
        self.memory.dense = self.adapter
        try:
            hits = self.memory.search(scope, QUERY, NOW)
            if not self.candidates():
                self.cache.clear()
            return [(h.fact.revision, h.reason, h.score.hex()) for h in hits]
        finally:
            self.memory.dense = None


class PinnedEmbeddingProof(unittest.TestCase):
    def setUp(self):
        self.store = Store(":memory:")
        self.addCleanup(self.store.db.close)
        db = self.store.db
        self.assertEqual(db.execute("PRAGMA database_list").fetchone()[2], "")
        mem = self.store.memory
        self.memory = mem
        for moment, message in ((NOW, OLD), (NOW, NEW), (NOW-7*DAY, "明天有面试")):
            chat = Chat(self.store, Mock(0), clock=lambda: moment)
            self.assertEqual(chat.send(message, lambda _: None), "done")
        self.rev = mem.versions("mock", "咖啡")[0].revision
        for i in range(19):
            mem.put("mock", f"谱号{i:03}", "合成资料", NOW)
        mem.put("mock", "面试-北辰", "暂停合成源", NOW)
        mem.mute("mock", "面试-北辰", True)
        mem.put("ollama", "咖啡", "异范围源", NOW)
        self.engine = FakeEngine()
        self.proof = Proof(mem, self.engine)

    def test_one_edit_only_reencodes_one_and_exact_full_result(self):
        full_engine = FakeEngine()
        full = Proof(self.memory, full_engine, reuse=False)
        first = self.proof.search()
        self.assertEqual(first, full.search())
        self.assertEqual([(rev, reason) for rev, reason, _ in first], [(self.rev, "语义")])
        self.assertEqual(self.memory.source("mock", self.rev), "自动提取 · " + NEW)
        self.assertEqual(self.engine.document_count(), 20)
        self.assertEqual(self.proof.search(), first)
        self.assertEqual(self.engine.document_count(), 20)
        self.memory.put("mock", "谱号000", "合成修订", NOW)
        self.assertEqual(self.proof.search(), full.search())
        self.assertEqual(self.engine.document_count(), 21)
        self.assertEqual(full_engine.document_count(), 40)
        expected = {"model": A, "truncate": False, "options": dict(TARGET.options)}
        for body in self.engine.calls + full_engine.calls:
            self.assertEqual({k: v for k, v in body.items() if k != "input"}, expected)
        self.assertEqual(self.engine.calls[-2]["input"], ["谱号000：合成修订"])

    def test_scopes_pause_expiry_private_and_withdrawal_never_encode(self):
        self.assertIsNone(self.proof.search(private=True))
        self.assertIsNone(self.proof.search(scope="ollama"))
        self.assertEqual(self.engine.calls, [])
        self.proof.search()
        payload = repr(self.engine.calls)
        for hidden in ("异范围源", "暂停合成源", "面试", "喜欢"):
            self.assertNotIn(hidden, payload)
        self.assertIsNone(self.memory.dense)
        self.assertEqual(self.memory.forget("mock", "咖啡"), 2)
        self.engine.calls.clear()
        self.assertEqual(self.proof.search(), [])
        self.assertEqual(self.engine.document_count(), 0)
        self.assertFalse(any(k[0] == self.rev for k in self.proof.cache))
        self.assertIsNone(self.memory.source("mock", self.rev))

    def test_a_b_a_metadata_and_echo_are_not_execution_proof(self):
        self.proof.search()
        self.memory.put("mock", "谱号000", "合成修订", NOW)
        def swap_for_query(reply, request):
            if request["input"] == [QUERY]:
                return reply._replace(executed=replace(TARGET, artifact=B))
            return reply
        self.engine.transform = swap_for_query
        self.assertEqual(self.proof.search(), [])
        self.assertEqual(self.engine.metadata.artifact, A)
        self.assertEqual(self.engine.calls[-1]["model"], A)
        self.assertEqual(self.proof.error, "实际执行代际无独立证明")
        self.assertEqual(self.proof.cache, {})
        self.engine.transform = lambda reply, req: reply
        self.engine.calls.clear()
        self.proof.search()
        self.assertEqual(self.engine.document_count(), 20)

    def test_unknown_remote_prefix_or_changed_metadata_fail_before_call(self):
        for gen in (replace(TARGET, artifact=A[:29]), replace(TARGET, artifact="display:alias"),
                    replace(TARGET, local=False), replace(TARGET, service_build="unknown"),
                    replace(TARGET, options=(("num_ctx", 4096),))):
            with self.subTest(generation=gen):
                proof = Proof(self.memory, self.engine, gen)
                self.assertEqual(proof.search(), [])
                self.assertEqual(self.engine.calls, [])
                self.assertEqual(proof.cache, {})
        self.engine.metadata = replace(TARGET, runtime="different")
        self.assertEqual(self.proof.search(), [])
        self.assertEqual(self.engine.calls, [])

    def test_fake_local_404_or_missing_actual_never_retries_alias(self):
        for failure in (lambda r: r._replace(status=404), lambda r: r._replace(executed=None),
                        lambda r: r._replace(executed=replace(TARGET, options=(("num_ctx", 8192),))),
                        lambda r: r._replace(executed=replace(TARGET, runtime="stand-in"))):
            with self.subTest(failure=failure):
                self.engine.calls.clear()
                self.engine.transform = lambda reply, request: failure(reply)
                self.assertEqual(self.proof.search(), [])
                self.assertEqual([req["model"] for req in self.engine.calls], [A])
                self.assertEqual(self.proof.cache, {})

    def test_partial_bad_shape_nonfinite_or_zero_never_publishes_docs(self):
        for bad in ([[0., 1., 0.]], [[math.inf, 1., 0., 0.]], [[math.nan, 1., 0., 0.]],
                    [[0., 0., 0., 0.]], [], [[False, 1., 0., 0.]], [[10**310, 1., 0., 0.]]):
            with self.subTest(bad=bad):
                def change_query(reply, request):
                    return (reply._replace(body={"model": A, "embeddings": bad})
                            if request["input"] == [QUERY] else reply)
                self.engine.calls.clear()
                self.engine.transform = change_query
                self.assertEqual(self.proof.search(), [])
                self.assertEqual([len(c["input"]) for c in self.engine.calls], [16, 4, 1])
                self.assertEqual(self.proof.cache, {})
        self.engine.calls.clear()
        self.engine.transform = lambda r, req: r._replace(body={"embeddings": []}) if len(req["input"]) == 4 else r
        self.assertEqual(self.proof.search(), [])
        self.assertEqual([len(c["input"]) for c in self.engine.calls], [16, 4])
        self.assertEqual(self.proof.cache, {})

    def test_refuse_uncommitted_or_changed_rows_before_promotion(self):
        db = self.store.db
        db.execute("BEGIN")
        db.execute("UPDATE facts SET value=? WHERE revision=?", ("未确认记录", self.rev))
        self.assertEqual(self.proof.search(), [])
        self.assertEqual(self.engine.calls, [])
        db.rollback()
        self.assertEqual(len(self.proof.search()), 1)
        self.assertFalse(any("未确认记录" in str(req) for req in self.engine.calls))
        def edit(reply, request):
            if request["input"] == [QUERY]:
                self.memory.put("mock", "谱号000", "已提交的新事实", NOW)
            return reply
        self.engine.transform = edit
        self.assertEqual(self.proof.search(), [])
        self.assertEqual(self.proof.error, "范围或事实快照已变化")
        self.assertEqual(self.proof.cache, {})


if __name__ == "__main__":
    unittest.main(verbosity=2)

