"""Profile and A/B exact dot products in isolated copies of Amadeus.

Run: python -I -B -X utf8 research/memory/hybrid_hotpath_gate.py
No model, real profile, network or package activation; Windows/Git/stdlib.
"""
import cProfile
from contextlib import closing
from dataclasses import dataclass
import importlib.util
import json
import math
from pathlib import Path
import pstats
import random
import shutil
import struct
import subprocess
import sys
import tempfile
from time import perf_counter_ns
import unittest

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
WIDTH = 1024
PREFIX = "amadeus-hot46-"


def require(ok, message):
    if not ok:
        raise AssertionError(message)


def existing_probe():
    spec = importlib.util.spec_from_file_location("hybrid_scale_probe", HERE / "hybrid_scale.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def profile(probe, Store, Dense):
    store = Store(":memory:")
    with closing(store.db):
        probe.fixture(store, 2048, 1)
        store.memory.dense = Dense(probe.StubEncoder())
        def search():
            return store.memory.search("mock", probe.PARAPHRASE, probe.NOW)
        search()
        with cProfile.Profile() as profiler:
            for _ in range(4):
                require(len(search()) == 1, "profile result")
        stats = pstats.Stats(profiler).stats
    use = {"queries": 4}
    for name in ("search", "scores", "rank", "versions", "<built-in method builtins.sum>"):
        entries = [v for k, v in stats.items()
                   if k[2] == name and (name.startswith("<") or
                   Path(k[0]).name in ("retrieval.py", "cognition.py"))]
        require(len(entries) == 1, ("missing or ambiguous profile function", name))
        use[name] = {"calls": entries[0][1], "cumulative_s": round(entries[0][3], 4)}
    return use


def bits(number):
    return struct.pack(">d", number).hex()


def normalized(parts):
    length = math.hypot(*parts)
    return [x / length for x in parts]


@dataclass
class Datum:
    revision: int
    key: str
    value: str


def kernel_parity(Dense):
    # Independent dense, signed adversarial cancellation, threshold neighbors,
    # duplicate values in different revisions, and the runtime's signed zero.
    r = random.Random(46)
    q_axis = [1., 0.] + [0.] * (WIDTH - 2)
    q_rand = normalized([r.uniform(-1, 1) for _ in range(WIDTH)])
    cancel_q = normalized([1., 1., -1., 1.] + [1.] * (WIDTH - 4))
    signed = normalized([1., 2. ** -39, 1., -.0] + [0.] * (WIDTH - 4))
    docs = [normalized([r.uniform(-1, 1) for _ in range(WIDTH)]) for _ in range(193)]
    for edge in (.52, .65, .68, 0.0):
        for x in (math.nextafter(edge, -1.), edge, math.nextafter(edge, 1.)):
            docs.append([x, math.sqrt(1 - x * x)] + [0.] * (WIDTH - 2))
    docs.extend((signed, signed.copy(), [-0.] * WIDTH))
    qs = [q_axis, q_rand, cancel_q]
    facts = [Datum(k, f"合成{k}", "文档") for k in range(len(docs))]
    vectors = {f"{d.key}：{d.value}": docs[d.revision] for d in facts}
    vectors.update({f"q{k}": q for k, q in enumerate(qs)})
    scorer = Dense(lambda batch: [vectors[t] for t in batch])
    for k, q in enumerate(qs):
        old = {d.revision: bits(sum(a*b for a, b in zip(q, v))) for d, v in zip(facts, docs)}
        new = {i: bits(x) for i, x in scorer.scores(facts, f"q{k}").items()}
        require(new == old, "IEEE-754 parity")
    return len(qs) * len(facts)


def unique_production(probe, Store, Dense):
    store = Store(":memory:")
    now = probe.NOW
    with closing(store.db):
        fixture = probe.fixture(store, 256, 1)
        revs, source, _ = fixture
        q1 = "从资料里找合成谱号"
        q2 = "核对谱号00123的详细原文"
        q3 = probe.PARAPHRASE
        qv = {
            q1: [1.] + [0.] * (WIDTH - 1),
            q2: normalized([-.2, .6, -.3] + [.01] * (WIDTH - 3)),
            q3: [0., 1.] + [0.] * (WIDTH - 2)
        }

        class Encoder:
            def __call__(self, texts):
                out = []
                for t in texts:
                    require("禁投" not in t and "异库" not in t and "过时噪声" not in t, "forbidden scope")
                    if t in qv:
                        v = qv[t]
                    elif t == "咖啡：已戒咖啡":
                        v = qv[q3].copy()
                    else:
                        rnd = random.Random(t)
                        # Every cached document uses independent normalized float objects
                        # and a close but distinct similarity to q1.
                        v = normalized([15 + rnd.random()] +
                                       [rnd.uniform(-.45, .45) for _ in range(WIDTH - 1)])
                    out.append(v)
                return out

        memory = store.memory
        memory.dense = Dense(Encoder())
        def snapshot(query):
            hits = memory.search("mock", query, now)
            return [(h.fact.revision, h.fact.key, h.fact.value, memory.source("mock", h.fact.revision),
                     h.reason, bits(h.score), bits(h.similarity)) for h in hits]
        timing = []
        wanted = snapshot(q1)
        require(len(wanted) == 5 and len(memory.dense.cache) == 258
                and len(set(map(id, memory.dense.cache.values()))) == 258, "unique top-5")
        for _ in range(20):
            start = perf_counter_ns()
            hits = memory.search("mock", q1, now)
            timing.append((perf_counter_ns() - start) / 1_000_000)
            require([h.fact.revision for h in hits] == [x[0] for x in wanted], "changed top-5")
        before = snapshot(q3)
        require(len(before) == 1 and before[0][0] == revs[-1] and probe.NEW_Q in before[0][3],
                "independent query source")
        require(store.db.execute("SELECT 1 FROM turns WHERE id=?", (source,)).fetchone(), "anchor")
        exact_control = snapshot(q2)
        require(exact_control[0][1] == "谱号00123" and exact_control[0][4] == "主题",
                "keyword outranked by similarity")
        memory.forget("mock", "咖啡")
        require(not snapshot(q3), "withdrawn reference")
        rebuilt = snapshot(q1)
        require(rebuilt == wanted, "withdraw changed unrelated ranking")
        timing.sort()
        return {
            "n": len(timing), "p50_ms": round(timing[9], 3), "p95_ms": round(timing[18], 3),
            "snapshot": {"topk": wanted, "keyword_control": exact_control, "source_control": before}
        }


def worker(is_baseline):
    root = Path.cwd().resolve()
    require(root.name in ("baseline", "candidate") and root.parent.name.startswith(PREFIX)
            and root.parent.parent == Path(tempfile.gettempdir()).resolve(), "unsafe workspace")
    sys.path.insert(0, str(root))
    from amadeus.core import Store
    from amadeus.retrieval import Dense
    probe = existing_probe()
    profiles = [probe.measure(k, v) for k, v in probe.SHAPES]
    compared = kernel_parity(Dense)
    unique = unique_production(probe, Store, Dense)
    suite = unittest.defaultTestLoader.discover(str(root / "tests"), pattern="test_retrieval.py")
    result = unittest.TextTestRunner().run(suite)
    require(result.testsRun == 7 and result.wasSuccessful(), "legacy regression")
    traced = profile(probe, Store, Dense) if is_baseline else None
    require(all(Path(m.__file__).resolve().is_relative_to(root / "amadeus")
                for n, m in sys.modules.items() if n == "amadeus" or n.startswith("amadeus.")),
            "active modules imported")
    print(json.dumps({"checked_bits": compared, "unique": unique, "profiles": profiles,
                      "profile": traced, "product_retrieval_tests": result.testsRun}, ensure_ascii=False))


def main(order):
    with tempfile.TemporaryDirectory(prefix=PREFIX) as tmp:
        root = Path(tmp).resolve()
        require(root.parent == Path(tempfile.gettempdir()).resolve() and not root.is_relative_to(ROOT),
                "unexpected temp root")
        paths = [*(ROOT / "amadeus").glob("*.py"), *(ROOT / "amadeus/cards").glob("*.json"),
                 ROOT / "tests/test_retrieval.py"]
        # Exercise the current checkout as candidate. Reconstruct the original
        # scorer by reversing its exact patch only in the disposable baseline.
        initial = root / "candidate"
        for source in paths:
            require(not source.is_symlink() and source.resolve().is_relative_to(ROOT), "unexpected file")
            dst = initial / source.relative_to(ROOT)
            dst.parent.mkdir(exist_ok=True, parents=True)
            shutil.copyfile(source, dst)
        baseline = root / "baseline"
        shutil.copytree(initial, baseline)
        patch = HERE / "hybrid_hotpath.patch"
        for flags in (["--check"], []):
            subprocess.run(["git", "apply", "--reverse", *flags, str(patch)],
                           cwd=baseline, check=True, timeout=10)
        reports = {}
        for label in order:
            proc = subprocess.run([sys.executable, "-I", "-S", "-B", "-X", "utf8", str(Path(__file__)),
                                   "--worker", label], cwd=root / label, check=True, timeout=45,
                                  stdout=subprocess.PIPE, encoding="utf-8")
            reports[label] = json.loads(proc.stdout)
        before, after = reports["baseline"], reports["candidate"]
        require(before["unique"]["snapshot"] == after["unique"]["snapshot"], "top-k / provenance change")
        for a, b in zip(before["profiles"], after["profiles"], strict=True):
            require(a["eligible_initial"] == b["eligible_initial"] and
                    a["checked_queries"] == b["checked_queries"] == 26, "fixture drift")
            for name, obs in a["observations"].items():
                ref = b["observations"][name]
                require((obs["docs_encoded"], obs["batches"]) == (ref["docs_encoded"], ref["batches"]),
                        "cache behavior changed")
        print(json.dumps({"execution_order": order, "results": reports}, ensure_ascii=False))


if __name__ == "__main__":
    if sys.argv[1:] in (["--worker", "baseline"], ["--worker", "candidate"]):
        worker(sys.argv[2] == "baseline")
    elif not sys.argv[1:]:
        main(("baseline", "candidate"))
    elif sys.argv[1:] == ["--candidate-first"]:
        main(("candidate", "baseline"))
    else:
        raise SystemExit("No custom paths, models or endpoints accepted.")
