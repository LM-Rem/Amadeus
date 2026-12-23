"""P3 live evidence: isolated ordinary AMF1, strict local HTTPS, synthetic content only."""
from contextlib import closing
from pathlib import Path
import ssl
import tempfile
import unittest
from unittest.mock import patch
from uuid import uuid4

from amadeus import web_live_context as ctx, web_provider_service as gate


def op():
    return str(uuid4())


class MemoryEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="amadeus-evidence118-")
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.pair = self.pair_at("cloud")

    def pair_at(self, node):
        pair = gate._Pair(self.root / f"{node}.db", node)
        self.addCleanup(pair.stop)
        return pair

    def agenda(self, title, day, *, aid=None):
        oid = op()
        data = {"op_id": oid, "title": title, "date": day}
        if aid:
            data["id"] = aid
        self.pair.state("agenda", data)
        return oid

    def talk(self, text, answer="そうね。｜待核对。", oid=None):
        oid = oid or op()
        self.pair.state("_computed_chat", ("fixture", {"text": text, "op_id": oid}, answer))
        return oid

    def test_literal_history_beyond_recent_window_not_fed_to_provider(self):
        old = self.talk("合成的实验笔记。", "はい。｜" + "甲" * 605 + "ＡＢＣ往期原文" + "乙" * 320)
        # Use the actual write path; only skip constructing the browser's unused FULL snapshot
        # on every fixture write. The first query is intentionally outside the 128-turn old window.
        with patch.object(self.pair.store, "_snapshot", return_value={}):
            for i in range(137):
                self.pair.store.apply("_computed_chat", ("fixture", {"op_id": op(), "text": f"对照{i}"}, "はい。｜好的。"))
        res = ctx.query_memory_evidence(self.pair, "abc往期")
        self.assertEqual([t["op_id"] for t in res["turns"]], [old])
        excerpt = res["turns"][0]["assistant_zh"]
        self.assertIn("ＡＢＣ往期原文", excerpt)
        self.assertLessEqual(len(excerpt), 240)
        self.assertIsNone(res["next_cursor"])
        normal = ctx.build_live_context(self.pair, "ABC往期")
        self.assertEqual(normal.history_turns, 6)
        self.assertNotIn("往期原文", str(normal.history_messages))
        self.assertFalse(ctx.build_private_context([], "abc往期").history_messages)
        self.assertFalse(ctx.build_live_context(None, "abc往期", enabled=False).history_messages)

    def test_query_paging_stable_sparse_and_invalidated(self):
        ids = [self.talk(("主题" if n in {0, 4, 5, 6} else "无关") + str(n)) for n in range(9)]
        pages, results = [], []
        cursor = None
        with patch.object(ctx, "_QUERY_SCAN", 2):
            for _ in range(12):
                page = ctx.query_memory_evidence(self.pair, "主题", cursor=cursor, max_turns=1)
                results.extend(t["op_id"] for t in page["turns"])
                pages.append(page)
                cursor = page["next_cursor"]
                if cursor is None:
                    break
            else:
                self.fail("pagination did not make progress")
        self.assertEqual(results, [ids[i] for i in [6, 5, 4, 0]])
        self.assertFalse(pages[0]["turns"])  # no match yet, but older events remain
        first = pages[0]["next_cursor"]
        with self.assertRaisesRegex(ValueError, "stale_memory_cursor"):
            ctx.query_memory_evidence(self.pair, "其他", cursor=first)
        with self.assertRaisesRegex(ValueError, "invalid_query"):
            ctx.query_memory_evidence(self.pair, "主题", cursor={**first, "op_id": "not-uuid"})
        self.talk("主题追加")
        with self.assertRaisesRegex(ValueError, "stale_memory_cursor"):
            ctx.query_memory_evidence(self.pair, "主题", cursor=first)

    def test_current_source_only_not_cooccurrence_and_equal_title_independent(self):
        item = self.agenda("旧纸桥", "2026-12-25")
        self.talk("旧纸桥演练", "いいよ。｜只是文字碰巧出现，不是引用。")
        old_chat = op()
        self.pair.state("chat", {"op_id": old_chat, "text": "旧纸桥定在哪天？"})
        first = ctx.query_memory_evidence(self.pair, "旧纸桥")
        self.assertEqual([r["op_id"] for r in first["agenda"][0]["linked_turns"]], [old_chat])
        new = self.agenda("纸桥乙", "2026-12-26", aid=item)
        old_search = ctx.query_memory_evidence(self.pair, "旧纸桥")
        a = old_search["agenda"][0]
        self.assertEqual([r["op_id"] for r in a["timeline"]], [item, new])
        self.assertEqual([r["current"] for r in a["timeline"]], [False, True])
        self.assertEqual(a["linked_turns"], [])
        self.assertNotIn(old_chat, [t["op_id"] for t in old_search["turns"]])
        history = ctx.build_live_context(self.pair, "回顾").history_messages
        self.assertNotIn("依据日程面板", str(history))
        new_chat = op()
        self.pair.state("chat", {"op_id": new_chat, "text": "纸桥乙定在哪天？"})
        now = ctx.query_memory_evidence(self.pair, "旧纸桥")["agenda"][0]
        self.assertEqual([t["op_id"] for t in now["linked_turns"]], [new_chat])
        self.assertEqual([t["kind"] for t in now["timeline"]], ["created", "revision"])
        self.agenda("纸桥乙", "2026-12-27")
        self.pair.state("delete", {"op_id": op(), "id": item})
        after = ctx.query_memory_evidence(self.pair, "纸桥乙")
        self.assertEqual(len(after["agenda"]), 1)
        self.assertNotEqual(after["agenda"][0]["id"], item)
        self.assertFalse(after["agenda"][0]["linked_turns"])
        self.assertFalse(after["turns"])

    def test_cross_node_duplicate_replay_rebuild_held_and_rollback(self):
        aid = self.agenda("合成日程", "2026-12-25")
        early = op()
        self.pair.state("chat", {"op_id": early, "text": "合成日程定在哪天？"})
        raw = self.pair.store.export(0)
        pc = self.pair_at("pc")
        pc.store.ingest(raw)
        duplicate = op()
        self.talk("两端独立发送的同一轮", oid=duplicate)
        pc.state("_computed_chat", ("fixture", {"op_id": duplicate, "text": "两端独立发送的同一轮"}, "そうね。｜待核对。"))
        pc.store.ingest(self.pair.store.export(len(raw)))
        matched = ctx.query_memory_evidence(pc, "两端独立发送")
        self.assertEqual([t["op_id"] for t in matched["turns"]], [duplicate])
        pc.state("delete", {"op_id": op(), "id": aid})
        pc.store.ingest(raw)
        pc.store.rebuild()
        clear = ctx.query_memory_evidence(pc, "合成日程")
        self.assertFalse(clear["agenda"] or clear["turns"])
        # A held/unknown source must not leak a previously admitted answer in either path.
        with closing(self.pair.store._open()) as db, db:
            db.execute("UPDATE events SET held=1 WHERE op_id=?", (aid,))
        self.assertFalse(ctx.query_memory_evidence(self.pair, "合成日程")["turns"])
        self.assertNotIn("依据日程面板", str(ctx.build_live_context(self.pair, "日程").history_messages))
        from dataclasses import replace
        self.pair.ledger.current = replace(self.pair.ledger.current, head_floor=self.pair.store.head() + 1)
        with self.assertRaisesRegex(ValueError, "stale_local_context"):
            ctx.query_memory_evidence(self.pair, "日程")

    def test_bounded_chronology_keeps_creation_and_latest_not_unrelated_titles(self):
        aid = self.agenda("合成主题", "2026-12-15")
        for d in range(16, 26):
            self.agenda("修订主题", f"2026-12-{d}", aid=aid)
        result = ctx.query_memory_evidence(self.pair, "合成主题")
        a, = result["agenda"]
        self.assertTrue(a["timeline_truncated"])
        self.assertEqual(len(a["timeline"]), 8)
        self.assertEqual(a["timeline"][0]["date"], "2026-12-15")
        self.assertEqual(a["timeline"][-1]["date"], "2026-12-25")
        self.assertTrue(a["timeline"][-1]["current"])
        self.assertEqual(len({r["op_id"] for r in a["timeline"]}), 8)
        no_details, = ctx.query_memory_evidence(self.pair, "合成主题", details=False)["agenda"]
        self.assertNotIn("timeline", no_details)
        self.assertNotIn("linked_turns", no_details)


class HTTPSMemoryTests(unittest.TestCase):
    def test_same_live_query_authenticated_local_continuation_and_withdrawal(self):
        from amadeus.web_live_preview import open_preview
        from research.clients.web_host_smoke import Client, make_certificate
        from tests.test_web_lan import _OPENSSL
        from tests.test_web_transport import _serve
        if not _OPENSSL:
            self.skipTest("requires OpenSSL for temporary loopback certificate")
        with tempfile.TemporaryDirectory(prefix="amadeus-live-evidence118-") as tmp:
            root = Path(tmp)
            cert, key = make_certificate(_OPENSSL, root)
            with open_preview(root / "state", "synthetic-live-room-118", cert, key,
                              avatar_pack=root / "missing.av86") as (server, _), _serve(server):
                client = Client(server.server_port, ssl.create_default_context(cafile=str(cert)))
                def query(q, cursor=None):
                    body = {"query": q} if cursor is None else {"query": q, "cursor": cursor}
                    return client.call("/api/live/memory/query", body)
                self.assertEqual(query("台架")[0], 401)
                client.login("synthetic-live-room-118", "synthetic-review")
                aid = op()
                self.assertEqual(client.call("/api/agenda", {"op_id": aid, "date": "2026-12-25", "title": "台架"})[0], 200)
                first = op()
                self.assertEqual(client.call("/api/chat", {"op_id": first, "text": "台架定在哪天？"})[0], 200)
                self.assertEqual(client.call("/api/chat", {"op_id": op(), "text": "无关内容"})[0], 200)
                with patch.object(ctx, "_QUERY_SCAN", 1):
                    status, res, _ = query("台架")
                    self.assertEqual(status, 200)
                    self.assertEqual(res["agenda"][0]["linked_turns"][0]["op_id"], first)
                    cur = res["next_cursor"]
                    self.assertIsNotNone(cur)
                    status, second, _ = query("台架", cur)
                    self.assertEqual(status, 200)
                    self.assertEqual([t["op_id"] for t in second["turns"]], [first])
                    self.assertFalse(second["agenda"])
                    self.assertEqual(client.call("/api/delete", {"op_id": op(), "id": aid})[0], 200)
                    self.assertEqual(query("台架", cur)[0], 409)
                    status, clean, _ = query("台架")
                    self.assertEqual(status, 200)
                    self.assertFalse(clean["agenda"] or clean["turns"])
