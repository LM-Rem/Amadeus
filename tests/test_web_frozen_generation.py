"""Internal input receipts, not a proof of model attention. Synthetic AMF1 and real loopback HTTPS."""
import json
from pathlib import Path
import ssl
import tempfile
from threading import Event
import time
import unittest
from uuid import uuid4

from amadeus import web_live_context as ctx, web_provider_service as gate


def op():
    return str(uuid4())


class FrozenSourcesTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="amadeus-frozen120-")
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.pair = gate._Pair(self.root / "cloud.db", "cloud")
        self.addCleanup(self.pair.stop)

    def add(self, i=0):
        aid = op()
        self.pair.state("agenda", {"op_id": aid, "title": f"合成日程{i}", "date": f"2026-12-{10+i:02d}"})
        return aid

    def commit(self, versions, text="事务验证", oid=None):
        oid = oid or op()
        self.pair.state("_computed_chat_with_sources",
                        ("fixture", {"op_id": oid, "text": text}, "はい。｜当时的生成回复。", versions))
        return oid

    def test_exact_job_scope_identical_text_answer_never_share_receipt(self):
        aid = self.add()
        def provider(prompt):
            return ctx.build_live_context(self.pair, prompt)
        jobs = ctx.FrozenInputJobs(provider)
        def runner(model, prompt, cancel):
            jobs.context_for(prompt)
            return "同一回复"
        jobs.generate("job-a", "m", "同一提示", Event(), runner)
        newer = op()
        self.pair.state("agenda", {"op_id": newer, "id": aid, "title": "合成日程0", "date": "2026-12-23"})
        jobs.generate("job-b", "m", "同一提示", Event(), runner)
        self.assertEqual(jobs.take("job-b", "m", "同一提示", "同一回复"), ((aid, "cloud", newer),))
        stale = jobs.take("job-a", "m", "同一提示", "同一回复")
        self.assertEqual(stale, ((aid, "cloud", aid),))
        with self.assertRaisesRegex(ValueError, "stale_input_sources"):
            self.commit(stale)
        with self.assertRaisesRegex(ValueError, "missing_frozen_context"):
            jobs.take("job-b", "m", "同一提示", "同一回复")
        jobs.generate("job-c", "m", "同一提示", Event(), runner)
        with self.assertRaisesRegex(ValueError, "missing_frozen_context"):
            jobs.take("job-c", "other", "同一提示", "同一回复")
        with self.assertRaisesRegex(ValueError, "missing_frozen_context"):
            jobs.generate("job-d", "m", "同一提示", Event(), lambda *_: "没读取本次输入")
        self.assertEqual([], self.pair.state()["messages"])

    def test_inherited_dependencies_not_silently_dropped_at_cap(self):
        ids = [self.add(i) for i in range(10)]
        self.commit(((ids[-1], "cloud", ids[-1]),), "仅此来源的最近回答")
        built = ctx.build_live_context(self.pair, "记忆", max_agenda=7)
        self.assertEqual(len(built.input_versions), 8)
        self.assertIn((ids[-1], "cloud", ids[-1]), built.input_versions)
        self.assertIn("仅此来源", str(built.history_messages))
        full = ctx.build_live_context(self.pair, "记忆", max_agenda=12)
        self.assertEqual(len(full.input_versions), 8)
        self.assertNotIn(ids[-1], {r[0] for r in full.input_versions})
        self.assertNotIn("仅此来源", str(full.history_messages))
        named = ctx.build_live_context(self.pair, "我想核对合成日程9。")
        self.assertIn(ids[-1], {r[0] for r in named.input_versions})
        self.assertIn("合成日程9", named.system_prompt)
        self.assertEqual(ctx.build_live_context(None, "无来源", enabled=False).input_versions, ())
        self.assertEqual(ctx.build_private_context([], "私密").input_versions, ())

    def test_new_ref_commits_with_winner_in_wire_and_is_redacted_on_both_nodes(self):
        aid = self.add()
        live = ctx.build_live_context(self.pair, "测试输入")
        oid = self.commit(live.input_versions)
        # No wire or schema bump; an existing peer can accept the same ordinary 'chat' action.
        wire = self.pair.store.export(0)
        self.assertEqual(wire[-1]["action"], "chat")
        self.assertEqual(wire[-1]["body"]["sources"], [[aid, "cloud", aid]])
        pc = gate._Pair(self.root / "pc.db", "pc")
        self.addCleanup(pc.stop)
        pc.store.ingest(wire)
        self.assertEqual(ctx.query_memory_evidence(pc, "")["agenda"][0]["linked_turns"][0]["op_id"], oid)
        self.pair.state("delete", {"op_id": op(), "id": aid})
        latest = self.pair.store.export(2)
        pc.store.ingest(latest)
        pc.store.ingest(wire)
        pc.store.rebuild()
        for pair in (self.pair, pc):
            self.assertEqual(ctx.query_memory_evidence(pair, "事务验证")["turns"], [])
            self.assertNotIn("当时的生成回复", str(pair.state()["messages"]))
        with self.assertRaisesRegex(ValueError, "stale_input_sources"):
            self.commit(live.input_versions)
        # Old, unattributed ordinary replies and private callbacks retain their old contracts.
        req = {"op_id": op(), "text": "旧入口记录"}
        self.pair.state("_computed_chat", ("old", req, "うん。｜旧入口。"))
        self.assertEqual(self.pair.store.export(0)[-1]["body"]["sources"], [])

    def test_budget_wrapper_debits_once_and_cancellation_debits_nothing(self):
        from amadeus import web_cloud_budget as budget
        class Plain:
            voice = False
            def generate(self, model, prompt, cancel):
                return "ordinary"
        class Tracked(Plain):
            def generate_for_job(self, job, model, prompt, cancel):
                return job
        for backend, expected in ((Plain(), "ordinary"), (Tracked(), "job-id")):
            path = self.root / ("budget-" + expected + ".db")
            budget.RequestBudget.create(path, daily=2, monthly=2)
            ledger = budget.RequestBudget(path)
            # The same delegate composition used by the live service, preserving its existing gate.
            from amadeus.web_cloud_text import CloudTextBackend
            class Adapter(type(backend), CloudTextBackend):
                def __init__(self):
                    pass
            wrapped = budget.wrap_text_backend(Adapter(), ledger)
            cancelled = Event()
            cancelled.set()
            with self.assertRaisesRegex(ValueError, "cancelled"):
                wrapped.generate_for_job("job-id", "m", "q", cancelled)
            self.assertEqual(ledger.usage()["remaining"], 2)
            self.assertEqual(wrapped.generate_for_job("job-id", "m", "q", Event()), expected)
            self.assertEqual(ledger.usage()["remaining"], 1)

    def test_duplicate_or_unrepresentable_sources_fail_before_receipt(self):
        a = self.add()
        r = (a, "cloud", a)
        for bad in ((r,) * 9, (r, r), ((a, "other", a),), ((a, "cloud", "bad"),), [r]):
            oid = op()
            with self.assertRaisesRegex(ValueError, "invalid_frozen_sources"):
                self.commit(bad, oid=oid)
            self.assertFalse(self.pair.store.compute_committed(oid, self.pair.store.compute_key("fixture", "事务验证")))
        for valid_but_stale in (((a, "pc", a),), ((op(), "cloud", op()),)):
            with self.assertRaisesRegex(ValueError, "stale_input_sources"):
                self.commit(valid_but_stale)


class LiveGeneratedTurnTest(unittest.TestCase):
    def test_live_http_generation_commits_then_racing_reschedule_and_withdraw_refuse_save(self):
        from amadeus.web_live_preview import open_preview
        from research.clients.web_host_smoke import Client, make_certificate
        from tests.test_web_lan import _OPENSSL
        from tests.test_web_transport import _serve
        if not _OPENSSL:
            self.skipTest("requires OpenSSL for loopback TLS")
        with tempfile.TemporaryDirectory(prefix="amadeus-frozen120-http-") as tmp:
            root = Path(tmp)
            cert, key = make_certificate(_OPENSSL, root)
            pw = "synthetic-room-password120"
            with open_preview(root / "state", pw, cert, key, avatar_pack=root/"no-avatar") as (srv, _), _serve(srv):
                client = Client(srv.server_port, ssl.create_default_context(cafile=str(cert)))
                client.login(pw, "fixture-owner")
                aid = op()
                client.api("agenda", {"op_id": aid, "title": "合成纸塔", "date": "2026-12-25"})
                original = srv.live_text._post
                wait_for_input, release = Event(), Event()
                sent = []
                def observed(host, path, body, token, guard):
                    sent.append(json.loads(body)["messages"])
                    wait_for_input.set()
                    if not release.wait(10):
                        raise TimeoutError("local test did not release provider double")
                    return original(host, path, body, token, guard)
                srv.live_text._post = observed
                def submit(text):
                    wait_for_input.clear()
                    release.clear()
                    oid = op()
                    turn = client.api("current76/new", {"op_id": oid, "text": text, "confirm_current_text": True})["turn"]
                    self.assertTrue(wait_for_input.wait(8))
                    return oid, turn
                def result(turn):
                    release.set()
                    for _ in range(180):
                        reply = client.api("current76/show", {"turn": turn})
                        if reply["status"] not in ("queued", "running"):
                            return reply["status"]
                        time.sleep(.03)
                    self.fail("local test reply timed out")
                try:
                    good, turn = submit("第一次合成请求")
                    self.assertIn("合成纸塔", sent[-1][0]["content"])
                    self.assertEqual(result(turn), "done")
                    read = client.api("live/memory/query", {"query": "合成纸塔"})
                    self.assertEqual(read["agenda"][0]["linked_turns"][0]["op_id"], good)
                    for mutation in ("agenda", "delete"):
                        bad, turn = submit("不能持久化本轮" + mutation)
                        change = {"op_id": op(), "id": aid}
                        if mutation == "agenda":
                            change.update(title="合成纸塔", date="2026-12-29")
                        client.api(mutation, change)
                        self.assertEqual(result(turn), "failed")
                        self.assertFalse(any(e["op_id"] == bad for e in srv.replica.store.export(0)))
                    self.assertEqual(len(sent), 3)
                    self.assertEqual(client.api("live/memory/query", {"query": "第一次合成请求"})["turns"], [])
                finally:
                    release.set()
