"""End-to-end sampling without opening the network or invoking a real model."""
import http.client
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from contextlib import redirect_stdout

from amadeus.local import GEMMA, MODELS
from research.personality import benchmark as b, local_benchmark as local


ALT = MODELS[0]


class Reply(io.BytesIO):
    def __init__(self, value, status=200):
        self.status = status
        if not isinstance(value, bytes):
            value = json.dumps(value, ensure_ascii=False).encode()
        super().__init__(value)


class FakeDaemon:
    def __init__(self):
        self.tags = {GEMMA: "a" * 64, ALT: "b" * 64}
        self.paths = []
        self.chats = []
        self.show_extra = {}
        self.bad_reply = set()
        self.redirect = False

    def connect(self, host, port, timeout):
        if (host, port) != ("127.0.0.1", 11434):
            raise AssertionError("non-loopback request")
        fake = self

        class Connection:
            def request(self, method, path, body=None, headers=None):
                fake.paths.append((method, path))
                if (method, path) == ("GET", "/api/tags"):
                    self.result = Reply({"models": [{"name": n} for n in fake.tags]},
                                        status=302 if fake.redirect else 200)
                    return
                payload = json.loads(body)
                model = payload["model"]
                if model not in fake.tags:
                    raise AssertionError("attempt to load absent model")
                if (method, path) == ("POST", "/api/show"):
                    self.result = Reply({"details": {"format": "gguf"},
                                         "modelfile": "FROM D:\\fixtures\\blobs\\sha256-" + fake.tags[model],
                                         **fake.show_extra.get(model, {})})
                    return
                if (method, path) != ("POST", "/api/chat"):
                    raise AssertionError("unexpected route")
                fake.chats.append(payload)
                content = ("unvalidated" if model in fake.bad_reply else
                           json.dumps({"ja": "わかったわ。", "zh": "明白了。"}, ensure_ascii=False))
                self.result = Reply({"message": {"content": content}, "done": True, "done_reason": "stop"})

            def getresponse(self):
                return self.result

            def close(self):
                pass

        return Connection()


class LocalSampling(unittest.TestCase):
    def setUp(self):
        root = Path(__file__).resolve().parents[1]
        build = root / "build"
        build.mkdir(exist_ok=True)
        temp = TemporaryDirectory(dir=build)
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.fake = FakeDaemon()
        for patcher in (patch.object(b, "BASE", self.base),
                        patch.object(http.client, "HTTPConnection", side_effect=self.fake.connect),
                        patch("socket.socket", side_effect=AssertionError("attempted real socket"))):
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_main_two_local_cards_and_actual_switch_to_blind_packet(self):
        with redirect_stdout(io.StringIO()):
            status = local.main(["acceptable", "--model", GEMMA, "--switch-model", ALT, "--prepare"])
        self.assertEqual(status, 0)
        run = self.base / "acceptable"
        source = b.read(run / "source.json")
        report = b.read(run / "sampling.json")
        self.assertEqual(report["delivered"], 16)
        self.assertEqual(len(self.fake.chats), 20)  # 16 scored, four actual pre-switch calls
        for p, c in zip(local.PROBES, source["cases"]):
            self.assertEqual(c["history"], local.protocol(p)["history"])
            self.assertEqual(c["answers"], ["わかったわ。｜明白了。"] * 2)
            for names in c["model_paths"]:
                self.assertEqual(names, [GEMMA, ALT] if p[3] else [GEMMA])
        calls = self.fake.chats
        for group in (calls[0:2], calls[-2:]):
            self.assertNotEqual(group[0]["messages"][0]["content"], group[1]["messages"][0]["content"])
            self.assertEqual(group[0]["messages"][1:], group[1]["messages"][1:])
        c = source["cases"][5]
        for call in [r for r in calls if r["messages"][-1]["content"] == c["question"]]:
            self.assertEqual(call["model"], ALT)
            self.assertEqual(len(call["messages"]), 1000)
            self.assertNotIn(c["evidence"], call["messages"][0]["content"])
            self.assertIn("format", call)
        self.assertNotIn("weight_blob", (run / "review/review.html").read_text("utf-8"))
        self.assertTrue((run / "review/ballot.csv").exists())
        self.assertEqual(b.evaluate(run)["偏好计数"]["未评"], 8)
        self.assertEqual(set(self.fake.paths), {("GET", "/api/tags"), ("POST", "/api/show"), ("POST", "/api/chat")})

    def test_missing_and_alias_do_not_invent_crossover(self):
        for name, alternate in (("empty", None), ("alias", ALT), ("absent", MODELS[1])):
            self.fake.tags[ALT] = self.fake.tags[GEMMA]
            run, report = local.supply(name, GEMMA, alternate)
            self.assertEqual(report["delivered"], 12)
            c = b.read(run / "source.json")["cases"][4]
            self.assertEqual(c["answers"], [None, None])
            self.assertEqual(c["model_paths"], [["未完成：切换前", "未完成：切换后"]] * 2)
            self.assertEqual(len([x for x in self.fake.chats if x["model"] != GEMMA]), 0)
            b.prepare(run)
            self.assertIn(b.MISSING, (run / "review/review.html").read_text("utf-8"))

    def test_cloud_or_unproven_primary_is_not_called_even_if_listed(self):
        for i, override in enumerate(({"remote_host": "remote.invalid"},
                                     {"modelfile": "FROM vendor/remote"},
                                     {"details": {"format": "unverified"}})):
            self.fake.show_extra[GEMMA] = override
            run, report = local.supply(f"blocked{i}", GEMMA, ALT)
            self.assertEqual(report["delivered"], 0)
            self.assertFalse(self.fake.chats)
            self.assertTrue(all(a is None for c in b.read(run / "source.json")["cases"] for a in c["answers"]))

    def test_partial_switch_receipt_and_no_answer_substitution(self):
        self.fake.bad_reply.add(ALT)
        run, report = local.supply("partial", GEMMA, ALT)
        self.assertEqual(report["delivered"], 12)
        c = b.read(run / "source.json")["cases"][5]
        self.assertEqual(c["answers"], [None, None])
        self.assertEqual(c["model_paths"][0], [GEMMA, "未完成：切换后"])
        receipt = next(r for r in report["records"] if r["case"] == c["id"])
        self.assertEqual([s["delivered"] for s in receipt["steps"]], [True, False])

    def test_all_generation_failures_and_partial_prepare(self):
        self.fake.bad_reply.add(GEMMA)
        buf = io.StringIO()
        with redirect_stdout(buf):
            self.assertEqual(local.main(["all-fail", "--switch-model", ALT, "--prepare"]), 1)
        zero = self.base / "all-fail"
        saved = (zero / "sampling.json").read_bytes()
        self.assertFalse((zero / "review").exists())
        self.assertIn("未生成正式盲评页", buf.getvalue())
        with self.assertRaises(FileExistsError):
            local.supply("all-fail")
        self.assertEqual(saved, (zero / "sampling.json").read_bytes())
        self.fake.bad_reply = {ALT}
        with redirect_stdout(io.StringIO()):
            self.assertEqual(local.main(["partial-page", "--switch-model", ALT, "--prepare"]), 1)
        partial = self.base / "partial-page"
        self.assertEqual(b.read(partial / "sampling.json")["delivered"], 12)
        html = (partial / "review/review.html").read_text("utf-8")
        self.assertIn(b.MISSING, html)
        for label in (GEMMA, ALT, "kurisu-v3", "kurisu-v5", "weight_blob"):
            self.assertNotIn(label, html)
        self.assertTrue((partial / "review/ballot.csv").exists())

    def test_explicit_models_paths_and_new_run_only(self):
        for model in ("anything:cloud", "http://remote.invalid"):
            with self.assertRaises(ValueError):
                local.supply("not-created", model)
        with self.assertRaises(ValueError):
            local.supply("../private")
        with self.assertRaises(ValueError):
            local.supply("invalid", cards=("kurisu-v3", "kurisu-v3"))
        run = self.base / "existing"
        run.mkdir()
        marker = run / "source.json"
        marker.write_text("untouched", encoding="utf-8")
        with self.assertRaises(FileExistsError):
            local.supply("existing")
        self.assertEqual(marker.read_text("utf-8"), "untouched")
        self.assertEqual(self.fake.paths, [])

    def test_model_only_tags_and_tab_separated_local_from(self):
        def format_variant(model=None):
            if model is None:
                return {"models": [{"model": n} for n in self.fake.tags]}
            return {"details": {"format": "GGUF"}, "modelfile":
                    'from\t"D:\\Synthetic Path\\blobs\\sha256-' + self.fake.tags[model] + '"'}
        with patch.object(local, "_query", side_effect=format_variant):
            run, report = local.supply("variant", GEMMA, ALT)
        self.assertEqual(report["delivered"], 16)
        self.assertNotIn("Synthetic Path", (run / "sampling.json").read_text("utf8"))

    def test_diagnostics_are_exact_per_tag_per_item_and_sanitized(self):
        def query(model=None):
            if model is None:
                return {"models": [{"model": ALT}, {"name": GEMMA.upper()}]}
            raise local.LookupFailure("HTTP 404（不跟随重定向）")
        with patch.object(local, "_query", side_effect=query):
            _, report = local.supply("reasons", GEMMA, ALT)
        self.assertIn("精确标签", report["preflight"][GEMMA])
        self.assertIn("HTTP 404", report["preflight"][ALT])
        self.assertTrue(all(GEMMA in r["result"] and "tags：" in r["result"] for r in report["records"]))
        self.assertEqual(self.fake.chats, [])

    def test_conflict_remote_or_ambiguous_inventory_does_not_generate(self):
        for row in ({"name": GEMMA, "model": ALT}, {"name": GEMMA, "remote_host": "hidden"},
                    {"model": GEMMA, "details": {"remote_model": "hidden"}}):
            with patch.object(local, "_query", return_value={"models": [row]}) as q:
                weights, reasons = local._weights([GEMMA])
            self.assertFalse(weights)
            self.assertNotIn("hidden", reasons[GEMMA])
            q.assert_called_once_with()

    def test_service_unavailable_leaves_explicit_absence(self):
        for i, mode in enumerate(("redirect", "offline")):
            self.fake.redirect = True
            scope = (patch.object(http.client, "HTTPConnection", side_effect=self.fake.connect)
                     if mode == "redirect" else patch.object(http.client, "HTTPConnection", side_effect=OSError()))
            with scope, redirect_stdout(io.StringIO()):
                self.assertEqual(local.main([f"down{i}", "--switch-model", ALT, "--prepare"]), 1)
            run = self.base / f"down{i}"
            self.assertFalse((run / "review").exists())
            self.assertEqual({p.name for p in run.iterdir()}, {"sampling.json", "source.json"})
            receipt = b.read(run / "sampling.json")
            self.assertEqual(receipt["delivered"], 0)
            self.assertEqual(len(receipt["records"]), 16)
            self.assertIn("新轮次名", receipt["next_step"])
        self.assertNotIn(("POST", "/api/chat"), self.fake.paths)


if __name__ == "__main__":
    unittest.main()
