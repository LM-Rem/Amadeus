"""Run the #39 opt-in candidate only on a temporary copy (Windows, Git, stdlib).
From repository root: python -I -B -X utf8 research/memory/hybrid_scale_gate.py
The regular Ollama backend has no immutable encoder identity; no switch in product.
"""
import importlib.util
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent


def require(test, message):
    if not test:
        raise AssertionError(message)


class Recorder:
    cache_identity = "fixture-v1"

    def __init__(self):
        self.docs = []
        self.questions = []

    def __call__(self, texts):
        out = []
        for t in texts:
            if "：" in t:
                self.docs.append(t)
                out.append((1., 0.) if "已戒咖啡" in t or "暂定信号" in t else (0., 1.))
            else:
                self.questions.append(t)
                out.append((1., 0.))
        return out


def guardrails(root):
    from amadeus.core import Chat, Store, cli_store
    from amadeus.providers import Mock
    from amadeus.retrieval import Dense
    now = 1_900_000_000
    phrase = "那杯饮品还在喝吗"
    source = "我已经戒掉咖啡了"
    dbpath = root / "only-synthetic.sqlite3"

    with cli_store(dbpath) as store:
        mem = store.memory
        chat = Chat(store, Mock(0), clock=lambda: now)
        for q in ("我喜欢喝咖啡", source):
            require(chat.send(q, lambda _: None) == "done" and chat.saved, "consolidation")
        rev = chat.saved[0]
        source_seq = store.db.execute("SELECT seq FROM turns WHERE question=?", (source,)).fetchone()[0]
        keep = mem.put("mock", "纸签", "青灰色", now)
        foreign = mem.put("other", "纸签", "另一色", now)
        enc = Recorder()
        mem.dense = Dense(enc)

        def ids(scope="mock", q=phrase):
            return [h.fact.revision for h in mem.search(scope, q, now)]

        require(ids() == [rev] and source in mem.source("mock", rev), "exact evidence")
        require("纸签：另一色" not in enc.docs and ids("other", "纸签") == [foreign], "scope")
        questions = len(enc.questions)
        require(not ids("empty") and not mem.dense.cache and len(enc.questions) == questions, "empty scope")
        enc.docs.clear()
        require(ids() == [rev] and "纸签：另一色" not in enc.docs, "returned scope")
        calls = len(enc.questions)
        chat.toggle_private()
        require(chat.send("这段合成私密文字", lambda _: None) == "done", "private delivery")
        require(len(enc.questions) == calls and not store.timeline.find("mock", "合成私密"), "private")
        chat.toggle_private()
        mem.mute("mock", "咖啡", True)
        enc.docs.clear()
        require(ids() == [] and not any("咖啡" in d for d in enc.docs), "muted vectors")
        mem.mute("mock", "咖啡", False)
        require(ids() == [rev], "unmute")
        # New encoder object with equal width and same token, then explicit generation change.
        replacement = Recorder()
        mem.dense.encoder = replacement
        require(ids() == [rev] and len(replacement.docs) == 2, "encoder swap")
        replacement.cache_identity = "fixture-v2"
        replacement.docs.clear()
        require(ids() == [rev] and len(replacement.docs) == 2, "same-width generation change")
        # Backend without an immutable generation keeps full invalidation on ordinary writes.
        replacement.cache_identity = None
        ids()
        mem.put("mock", "纸签", "新色", now)
        replacement.docs.clear()
        require(ids() == [rev] and len(replacement.docs) == 2, "unknown backend retained cache")
        replacement.cache_identity = "fixture-v3"
        ids()
        # Inject uncommitted synthetic rows, then force a rollback and revision ID reuse.
        store.db.execute("BEGIN")
        pending = store.db.execute("INSERT INTO facts(scope,name,value,recorded) VALUES(?,?,?,?)",
                                   ("mock", "临时标签", "暂定信号", now)).lastrowid
        in_transaction = ids()
        require(pending in in_transaction and pending not in mem.dense.cache, "dirty cache")
        store.db.rollback()
        reuse = mem.put("mock", "生效标签", "无关内容", now)
        require(reuse == pending and ids() == [rev], "stale hit after id reuse")
        # Automatic update inside delivery transaction should re-encode only its new version.
        replacement.docs.clear()
        require(chat.send("我不再喝咖啡了", lambda _: None) == "done" and chat.saved, "auto update")
        newer = chat.saved[0]
        ids()
        require(rev not in mem.dense.cache and newer in mem.dense.cache and
                replacement.docs == ["咖啡：不再饮用"], "only changed auto revision encoded")
        require(keep not in mem.dense.cache, "superseded manual revision")
        try:
            store.timeline.preview("mock", source_seq)
        except ValueError as exc:
            require("forget" in str(exc), "unexpected source-delete refusal")
        else:
            raise AssertionError("allowed orphaning an automatic extraction")
        store.archive.export()
        require(mem.forget("mock", "咖啡") == 3, "withdraw versions")
        require(not store.timeline.find("mock", "咖啡") and mem.source("mock", newer) is None,
                "original/evidence remained")
        replacement.docs.clear()
        require(ids() == [] and not replacement.docs and not store.db.execute(
            "SELECT 1 FROM turns WHERE seq=?", (source_seq,)).fetchone(), "withdrawal/encoding")
        store.archive.verify()
    dbpath.rename(root / "synthetic-withdrawn-main.sqlite3")
    with cli_store(dbpath, recover=True) as restored:
        restored.timeline.build()
        enc = Recorder()
        restored.memory.dense = Dense(enc)
        require(not restored.memory.search("mock", phrase, now) and
                not restored.timeline.find("mock", "咖啡") and
                not any("咖啡" in x for x in enc.docs), "archive resurrection")
        require(restored.memory.search("mock", "纸签", now)[0].fact.value == "新色", "restore control")
        require(restored.memory.source("other", foreign) is not None, "foreign lost")
    return "cross_scope,private,mute,source_guard,forget,rollback_id_reuse,DPAPI_restore+rebuild,encoder_rebind+generation,untagged_fallback,auto_revision"


def stage_worker():
    # Launched -I with cwd the checked isolated temp workspace. Never import active sources.
    root = Path.cwd().resolve()
    require(root.parent == Path(tempfile.gettempdir()).resolve() and root.name.startswith("ama-memory39-"),
            "not a disposable candidate root")
    sys.path.insert(0, str(root))
    spec = importlib.util.spec_from_file_location("hybrid_probe", HERE / "hybrid_scale.py")
    probe = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(probe)
    profiles = [probe.measure(k, v) for k, v in probe.SHAPES]
    for row in profiles:
        obs = row["observations"]
        require(obs["after_one_unrelated_edit"]["docs_encoded"] == 1 and
                obs["after_target_forget"]["docs_encoded"] == 0, "unnecessary document encoding")
    guarded = guardrails(root)
    import unittest
    suite = unittest.defaultTestLoader.discover(str(root / "check"), pattern="test_retrieval.py")
    result = unittest.TextTestRunner().run(suite)
    require(result.testsRun == 7 and result.wasSuccessful(), "retrieval regression")
    require(all(Path(m.__file__).resolve().is_relative_to(root / "amadeus")
                for n, m in sys.modules.items() if n == "amadeus" or n.startswith("amadeus.")),
            "active sources imported")
    print(json.dumps({"isolated_profiles": profiles, "guardrails": guarded, "product_retrieval_tests": result.testsRun}, ensure_ascii=False))


def main():
    with tempfile.TemporaryDirectory(prefix="ama-memory39-") as tmp:
        root = Path(tmp).resolve()
        require(root.parent == Path(tempfile.gettempdir()).resolve() and root != ROOT
                and not root.is_relative_to(ROOT), "unexpected temp root")
        for src in [*(ROOT / "amadeus").glob("*.py"), *(ROOT / "amadeus/cards").glob("*.json")]:
            require(not src.is_symlink() and src.resolve().is_relative_to(ROOT / "amadeus"),
                    "unexpected source path")
            dst = root / src.relative_to(ROOT)
            dst.parent.mkdir(exist_ok=True, parents=True)
            shutil.copyfile(src, dst)
        (root / "check").mkdir()
        shutil.copyfile(ROOT / "tests/test_retrieval.py", root / "check/test_retrieval.py")
        patch = HERE / "hybrid_scale_candidate.patch"
        for flags in (["--check"], []):
            subprocess.run(["git", "apply", *flags, str(patch)], cwd=root, check=True, timeout=15)
        subprocess.run([sys.executable, "-I", "-S", "-B", "-X", "utf8", str(Path(__file__).resolve()),
                        "--isolated-worker"], cwd=root, check=True, timeout=80)


if __name__ == "__main__":
    if sys.argv[1:] == ["--isolated-worker"]:
        stage_worker()
    elif not sys.argv[1:]:
        main()
    else:
        raise SystemExit("No custom paths, models or endpoints accepted.")
