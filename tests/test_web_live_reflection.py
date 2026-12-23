"""Daily read-only reflection: selected ordinary evidence, no provider or persisted diary."""
from contextlib import closing
from datetime import date
from http.client import HTTPSConnection
import json
from pathlib import Path
import sqlite3
import ssl
import tempfile
import unittest
from unittest.mock import patch
from uuid import uuid4

from amadeus import web_live_reflection as reflect, web_provider_service as gate


def op():
    return str(uuid4())


def stamp(day, minutes=12 * 60):
    return ((date.fromisoformat(day) - date(1970, 1, 1)).days * 86_400_000
            + (minutes - 8 * 60) * 60_000)


def review(start="2026-12-21", end="2026-12-22", **kw):
    return {"action": "review", "mode": "normal", "start": start, "end": end, **kw}


def select(v, ids, *, action="draft"):
    return {**review(v["start"], v["end"]), "action": action, "revision": v["revision"], "view": v["view"],
            **({"op_id": ids[0]} if action == "source" else {"selected": ids})}


def probe(v):
    return {**review(v["start"], v["end"]), "action": "validate", "revision": v["revision"], "view": v["view"]}


class SourceDiary(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="amadeus-journal127-")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.pair = gate._Pair(self.root / "test.db", "cloud")
        self.addCleanup(self.pair.stop)

    def timing(self, day, minutes):
        self.pair.store._anchor = None
        self.pair.store._clock = lambda: stamp(day, minutes)

    def record(self, question, answer="ええ。｜这是当时的答复。", *, day="2026-12-21", minutes=720):
        self.timing(day, minutes)
        oid = op()
        self.pair.state("_computed_chat", ("fixture", {"op_id": oid, "text": question}, answer))
        return oid

    def test_selection_preserves_distinct_speakers_chronology_and_verbatim_sources(self):
        base = self.record("经历「纸桥」：我试了折叠方案。", day="2026-12-21", minutes=1420)
        expect = self.record("问观点「纸桥」：这个方案有必要吗？", "はい。｜可先测试。",
                             day="2026-12-21", minutes=1430)
        changed = self.record("更正经历「纸桥」：实际测试的是直板。", day="2026-12-22", minutes=0)
        repeat = self.record("问观点「纸桥」：这个方案有必要吗？", "いいえ。｜先看数据。",
                             day="2026-12-22", minutes=1)
        ref = self.record("问承诺「复核」：可以替我检查吗？", day="2026-12-22", minutes=2)
        head = self.pair.store.head()
        v = reflect.handle(self.pair, review())
        self.assertEqual([[s["op_id"] for s in d["sources"]] for d in v["days"]],
                         [[base, expect], [changed, repeat, ref]])
        self.assertEqual(set(v["recommended"]), {base, expect, changed, repeat, ref})
        self.assertIsNone(v["draft"])
        draft = reflect.handle(self.pair, select(v, [repeat, changed, base, expect]))["draft"]
        self.assertEqual(draft["source_ids"], [base, expect, changed, repeat])
        self.assertEqual([o["source_ids"] for o in draft["observations"]], [[base, changed], [expect, repeat]])
        self.assertIn("不据此断言立场发生变化", draft["text"])
        self.assertIn("你：“更正经历", draft["text"])
        self.assertIn("当时的答复：“先看数据。", draft["text"])
        self.assertNotIn("可以替我检查", draft["text"])
        original = reflect.handle(self.pair, select(v, [repeat], action="source"))["source"]
        self.assertEqual(original["answer"], "いいえ。｜先看数据。")
        self.assertEqual(self.pair.store.head(), head)
        self.assertEqual(self.pair.store.received(), 0)
        with closing(self.pair.store._open()) as db:
            self.assertFalse(db.execute("SELECT name FROM sqlite_master WHERE name LIKE '%diary%'").fetchall())

    def test_explicit_relation_requires_both_preceding_sources_not_adjacent_similar_text(self):
        orphan = self.record("更正经历「甲」：更正早先的输入。")
        a = self.record("经历「甲」：草稿。", minutes=722)
        b = self.record("经历「乙」：复核。", minutes=724)
        link = self.record("关联经历「甲」「乙」：草稿用于复核。", minutes=725)
        invalid = self.record("关联经历「甲」「甲」：没有两端。", minutes=726)
        ordinary = self.record("我猜草稿和复核有关。", minutes=728)
        v = reflect.handle(self.pair, review())
        seen = {s["op_id"]: s for d in v["days"] for s in d["sources"]}
        self.assertEqual(seen[invalid]["kind"], "普通对话")
        d = reflect.handle(self.pair, select(v, [orphan, a, b, link, ordinary]))["draft"]
        self.assertEqual([x["source_ids"] for x in d["observations"]], [[a, b, link]])
        self.assertEqual(d["questions"][0]["source_ids"], [orphan])
        partial = reflect.handle(self.pair, select(v, [a, link]))["draft"]
        self.assertFalse(partial["observations"])

    def test_cap_range_and_bounds_checks_are_explicit(self):
        earlier = self.record("其他日期", day="2026-12-20", minutes=1439)
        for n in range(10):
            self.record("一般事项" + str(n), minutes=n)
        v = reflect.handle(self.pair, review("2026-12-21", "2026-12-21"))
        d, = v["days"]
        self.assertTrue(d["partial"])
        self.assertEqual(len(d["sources"]), 8)
        self.assertEqual(v["recommended"], [d["sources"][-1]["op_id"]])
        keys = [r["op_id"] for r in d["sources"]]
        for picked in ([], keys + [op()], ["bad"], [keys[0], keys[0]]):
            with self.assertRaisesRegex(ValueError, "invalid_payload"):
                reflect.handle(self.pair, select(v, picked))
        with self.assertRaisesRegex(ValueError, "stale_reflection"):
            reflect.handle(self.pair, select(v, [earlier]))
        for start, end in (("2026-12-22", "2026-12-21"), ("2026-12-01", "2026-12-09"),
                           ("2026-02-29", "2026-03-01"), ("20261221", "2026-12-21")):
            with self.assertRaisesRegex(ValueError, "invalid_payload"):
                reflect.handle(self.pair, review(start, end))
        with self.assertRaisesRegex(ValueError, "stale_reflection"):
            reflect.handle(self.pair, {**select(v, [keys[0]]), "view": "0" * 64})

    def test_validate_is_metadata_only_and_binds_visible_range_node_and_version(self):
        self.record("合成：已展示的轮次。")
        v = reflect.handle(self.pair, review())
        req = probe(v)
        expected = {"mode": "normal", "revision": v["revision"], "view": v["view"]}
        other = gate._Pair(self.root / "other.db", "cloud")
        self.addCleanup(other.stop)
        other.state("_computed_chat", ("fixture", {"op_id": op(), "text": "other"}, "はい。｜测试。"))
        self.assertEqual(other.store.state()["revision"], v["revision"])
        traced = []
        real_open = self.pair.store._open
        def only_metadata():
            db = real_open()
            def allow(action, tab, col, *_):
                if action == sqlite3.SQLITE_READ:
                    traced.append(tab)
                    if tab != "replica":
                        return sqlite3.SQLITE_DENY
                return sqlite3.SQLITE_OK
            db.set_authorizer(allow)
            return db
        with patch.object(self.pair.store, "_open", side_effect=only_metadata), patch.object(
                reflect, "_collect", side_effect=AssertionError("validate fetched conversation content")):
            self.assertEqual(reflect.handle(self.pair, req), expected)
            self.assertEqual(set(traced), {"replica"})
            for mismatched in ({**req, "start": req["end"]}, {**req, "view": "0"*64}, {**req, "revision": 0}):
                with self.assertRaisesRegex(ValueError, "stale_reflection"):
                    reflect.handle(self.pair, mismatched)
            with self.assertRaisesRegex(ValueError, "stale_reflection"):
                reflect.handle(other, req)
        with patch.object(reflect.memory, "_verify_and_read", side_effect=AssertionError("private read")):
            self.assertEqual(reflect.handle(None, {**req, "mode": "private"}),
                             {"mode": "private", "revision": None, "view": None})
        with self.assertRaisesRegex(ValueError, "invalid_payload"):
            reflect.handle(self.pair, {**req, "selected":[]})
        self.record("另一轮变更。")
        with self.assertRaisesRegex(ValueError, "stale_reflection"):
            reflect.handle(self.pair, req)

    def test_truncation_never_creates_false_cross_day_question_association(self):
        prefix = "甲" * 300
        oid = self.record(prefix + "一？")
        diffq = self.record(prefix + "二？", day="2026-12-22", minutes=1)
        v = reflect.handle(self.pair, review())
        self.assertEqual(v["days"][0]["sources"][0]["user_text"], v["days"][1]["sources"][0]["user_text"])
        d = reflect.handle(self.pair, select(v, [oid, diffq]))["draft"]
        self.assertNotIn("完全相同的问题", d["text"])
        src = reflect.handle(self.pair, select(v, [oid], action="source"))["source"]
        self.assertEqual(src["user_text"], prefix + "一？")

    def test_private_never_reads_and_stale_source_never_reappears_after_replay_or_restore(self):
        self.timing("2026-12-21", 720)
        aid = op()
        self.pair.state("agenda", {"op_id": aid, "title": "合成日程", "date": "2026-12-27"})
        chat = op()
        self.pair.state("chat", {"op_id": chat, "text": "合成日程定在哪天？"})
        v = reflect.handle(self.pair, review())
        full = self.pair.store.export(0)
        with patch.object(reflect.memory, "_verify_and_read", side_effect=AssertionError("private read")):
            for req in (review(), select(v, [chat]), select(v, [chat], action="source")):
                r = reflect.handle(None, {**req, "mode": "private"})
                self.assertFalse(r["days"] or r["recommended"] or r["draft"] or r["source"] or r["view"])
        # Save an early synthetic test snapshot. Never use the product or user database here.
        previous = self.root / "old-test.db"
        with closing(self.pair.store._open()) as inc, closing(sqlite3.connect(previous)) as out:
            inc.backup(out)
        self.pair.state("agenda", {"op_id": op(), "id": aid, "title": "合成日程", "date": "2026-12-29"})
        for req in (select(v, [chat]), select(v, [chat], action="source")):
            with self.assertRaisesRegex(ValueError, "stale_reflection"):
                reflect.handle(self.pair, req)
        self.assertFalse(reflect.handle(self.pair, review())["days"][0]["sources"])
        self.pair.state("delete", {"op_id": op(), "id": aid})
        pc = gate._Pair(self.root / "pc.db", "pc")
        self.addCleanup(pc.stop)
        pc.store.ingest(self.pair.store.export(0))
        pc.store.ingest(full)
        pc.store.rebuild()
        self.assertFalse(reflect.handle(pc, review())["days"][0]["sources"])
        with closing(sqlite3.connect(previous)) as inc, closing(self.pair.store._open()) as out:
            inc.backup(out)
        for req in (review(), probe(v)):
            with self.assertRaisesRegex(ValueError, "stale_local_context"):
                reflect.handle(self.pair, req)


class DailyReflectionHTTP(unittest.TestCase):
    def test_auth_origin_csrf_review_draft_withdrawal_and_ordinary_isolation(self):
        from amadeus.web_live_preview import open_preview
        from research.clients.web_host_smoke import Client, make_certificate
        from tests.test_web_lan import _OPENSSL
        from tests.test_web_transport import _serve
        if not _OPENSSL:
            self.skipTest("temporary TLS requires OpenSSL")
        with tempfile.TemporaryDirectory(prefix="amadeus-live-reflection127-") as tmp:
            root = Path(tmp)
            cert, key = make_certificate(_OPENSSL, root)
            pw = "synthetic-room127-password"
            with open_preview(root / "state", pw, cert, key, avatar_pack=root / "not-a-role.av86") as (srv, _), _serve(srv):
                p = srv.replica
                p.store._anchor = None
                p.store._clock = lambda: stamp("2026-12-21")
                trusted = ssl.create_default_context(cafile=str(cert))
                c = Client(srv.server_port, trusted)
                path = "/api/live/reflection"
                self.assertEqual(c.call(path, review())[0], 401)
                c.login(pw, "browser-fixture")
                for headers in ({"Origin": "https://example.invalid"}, {"X-CSRF-Token": "wrong-synthetic"}):
                    h = {"Content-Type": "application/json", "Origin": c.origin, "Cookie": c.cookie,
                         "X-CSRF-Token": c.csrf, **headers}
                    with closing(HTTPSConnection("127.0.0.1", srv.server_port, context=trusted, timeout=3)) as conn:
                        conn.request("POST", path, json.dumps(review()).encode(), headers=h)
                        with closing(conn.getresponse()) as response:
                            response.read()
                            self.assertEqual(response.status, 403)
                aid, rid = op(), op()
                c.api("agenda", {"op_id": aid, "title": "合成日程", "date": "2026-12-24"})
                c.api("chat", {"op_id": rid, "text": "合成日程定在哪天？"})
                # Reflections never invoke an LLM/TTS even if a model is otherwise available.
                with patch.object(srv.live_text, "generate", side_effect=AssertionError("unexpected live generation")):
                    v = c.api("live/reflection", review())
                    self.assertEqual(v["days"][0]["sources"][0]["op_id"], rid)
                    self.assertEqual(c.api("live/reflection", probe(v)),
                                     {"mode": "normal", "revision": v["revision"], "view": v["view"]})
                    self.assertEqual(c.api("live/reflection", select(v, [rid]))["draft"]["source_ids"], [rid])
                    self.assertEqual(c.api("live/reflection", select(v, [rid], action="source"))["source"]["op_id"], rid)
                    self.assertFalse(c.api("live/reflection", {**select(v, [rid]), "mode":"private"})["days"])
                    c.api("delete", {"op_id": op(), "id": aid})
                    for payload in (select(v, [rid]), select(v, [rid], action="source"), probe(v)):
                        status, error, _ = c.call(path, payload)
                        self.assertEqual(status, 409)
                        self.assertIn("stale_reflection", str(error))
                    fresh = c.api("live/reflection", review())
                    self.assertFalse(fresh["recommended"])
                    self.assertFalse(fresh["days"][0]["sources"])
