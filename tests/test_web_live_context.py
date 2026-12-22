"""Unit and isolated-replica tests for amadeus.web_live_context."""
from datetime import datetime, timezone
from pathlib import Path
from threading import Lock
import tempfile
import time
import unittest
from uuid import uuid4

from amadeus import web_live_context as live_ctx, web_provider_service as gate


class LiveContextUnitTests(unittest.TestCase):
    def test_parse_face_whitelist(self):
        for valid in ("neutral", "smile", "shy", "surprise", " SMILE "):
            self.assertIn(live_ctx.parse_face(valid), live_ctx.VALID_FACES)
        for invalid in (None, "", "angry", "happy", 123, ["smile"]):
            self.assertEqual(live_ctx.parse_face(invalid), "neutral")

    def test_strip_bilingual_and_skip_withdrawn(self):
        self.assertEqual(live_ctx._strip_bilingual_for_history("こんにちは。｜你好。"), "你好。")
        self.assertEqual(
            live_ctx._strip_bilingual_for_history("【离线模拟】原答复引用的日程已修改或撤回。请重新询问。"),
            "",
        )

    def test_stateless_and_private_contexts_use_persona_card(self):
        fixed = lambda: datetime(2026, 12, 22, 14, 0, tzinfo=timezone.utc)
        ctx = live_ctx.build_live_context(None, "今天实验终于跑通了！", enabled=False, now_fn=fixed)
        self.assertEqual(ctx.context_mode, "stateless")
        self.assertEqual(ctx.history_turns, 0)
        self.assertEqual(ctx.agenda_count, 0)
        self.assertIn("2026-12-22 22:00（北京时间）", ctx.system_prompt)
        self.assertIn("无记忆单轮模式", ctx.system_prompt)

        pctx = live_ctx.build_private_context(
            [("u1", "はい1。｜好的1。"), ("u2", "はい2。｜好的2。"), ("u3", "はい3。｜好的3。"), ("u4", "はい4。｜好的4。"), ("u5", "はい5。｜好的5。")],
            "你还记得吗？",
            now_fn=fixed,
        )
        import json as _json
        self.assertTrue(pctx.private)
        self.assertEqual(pctx.context_mode, "private")
        self.assertEqual(pctx.history_turns, 4)  # bounded to last 4 pairs
        self.assertEqual(pctx.history_messages[0]["content"], "u2")
        self.assertEqual(
            _json.loads(pctx.history_messages[1]["content"]),
            {"ja": "はい2。", "zh": "好的2。"},
        )
        self.assertIn("私密会话模式", pctx.system_prompt)
        self.assertIn("不要混入任何日语假名", pctx.system_prompt)

    def test_replica_memory_provenance_deletion_and_rollback(self):
        with tempfile.TemporaryDirectory(prefix="amadeus-livectx-") as tmp:
            db = Path(tmp) / "cloud.db"
            pair = gate._Pair(db, "cloud")
            try:
                # Create and reschedule an agenda item
                st = pair.state("agenda", {"op_id": str(uuid4()), "title": "纸桥实验", "date": "2026-12-25"})
                aid = st["agenda"][0]["id"]
                pair.state("agenda", {"op_id": str(uuid4()), "id": aid, "title": "纸桥实验", "date": "2026-12-29"})
                # Create a second item that will be deleted
                st2 = pair.state("agenda", {"op_id": str(uuid4()), "title": "已取消会议", "date": "2026-12-26"})
                del_id = [a["id"] for a in st2["agenda"] if a["title"] == "已取消会议"][0]
                pair.state("delete", {"op_id": str(uuid4()), "id": del_id})
                # Record an ordinary bilingual turn
                pair.state(
                    "_computed_chat",
                    ("qwen-flash", {"op_id": str(uuid4()), "text": "我们聊聊纸桥实验"}, "いいわよ。｜好的，我们来聊。"),
                )

                import json as _json
                ctx = live_ctx.build_live_context(pair, "纸桥实验进展如何？", enabled=True)
                self.assertEqual(ctx.context_mode, "memory")
                self.assertEqual(ctx.agenda_count, 1)
                self.assertEqual(ctx.history_turns, 1)
                self.assertEqual(
                    _json.loads(ctx.history_messages[1]["content"]),
                    {"ja": "いいわよ。", "zh": "好的，我们来聊。"},
                )
                self.assertIn("2026-12-29", ctx.system_prompt)
                self.assertIn("原定 2026-12-25", ctx.system_prompt)
                self.assertNotIn("已取消会议", ctx.system_prompt)
                self.assertEqual(ctx.sources[0]["original_date"], "2026-12-25")
                self.assertEqual(ctx.sources[0]["current_date"], "2026-12-29")
                self.assertTrue(ctx.sources[0]["revised"])

                # Provenance query finds active item & turn, never deleted item
                ev = live_ctx.query_memory_evidence(pair, "纸桥")
                self.assertEqual(len(ev["agenda"]), 1)
                self.assertEqual(ev["agenda"][0]["original_date"], "2026-12-25")
                self.assertEqual(len(ev["turns"]), 1)
                self.assertEqual(ev["turns"][0]["assistant_zh"], "好的，我们来聊。")
                self.assertEqual(live_ctx.query_memory_evidence(pair, "已取消会议")["agenda"], [])

                # Rollback floor mismatch raises stale_local_context
                # Advance floor past current head to simulate a rolled-back DB file
                from dataclasses import replace
                pair.ledger.current = replace(pair.ledger.current, head_floor=pair.store.head() + 5)
                with self.assertRaises(ValueError) as cm:
                    live_ctx.build_live_context(pair, "测试", enabled=True)
                self.assertEqual(str(cm.exception), "stale_local_context")
                with self.assertRaises(ValueError) as cm2:
                    live_ctx.query_memory_evidence(pair, "")
                self.assertEqual(str(cm2.exception), "stale_local_context")
            finally:
                pair.stop()

    def test_private_turn_manager_lifecycle_and_wipe(self):
        mgr = live_ctx.PrivateTurnManager(Lock())
        seen_history = []

        def runner(prompt, history, cancel_ev):
            seen_history.append((prompt, len(history)))
            return "テストよ。｜是私密测试。", {"face": "shy", "history_turns": len(history)}

        t1 = mgr.new("s1", {"op_id": str(uuid4()), "text": "秘密一", "confirm_current_text": True}, runner)["turn"]
        for _ in range(50):
            r1 = mgr.show("s1", t1)
            if r1["status"] == "done":
                break
            time.sleep(0.02)
        self.assertEqual(r1["status"], "done")
        self.assertEqual(r1["meta"]["face"], "shy")
        self.assertEqual(r1["meta"]["private"], True)
        self.assertEqual(seen_history[0], ("秘密一", 0))

        # Second turn sees first turn in RAM
        t2 = mgr.new("s1", {"op_id": str(uuid4()), "text": "秘密二", "confirm_current_text": True}, runner)["turn"]
        for _ in range(50):
            r2 = mgr.show("s1", t2)
            if r2["status"] == "done":
                break
            time.sleep(0.02)
        self.assertEqual(r2["status"], "done")
        self.assertEqual(seen_history[1], ("秘密二", 1))

        # Single-use speech slot check
        _, ja = mgr.take_speech("s1", t2, 0, "send-reviewed-japanese-segment-once")
        self.assertEqual(ja, "テストよ。")
        mgr.release_speech()
        with self.assertRaises(ValueError):
            mgr.take_speech("s1", t2, 0, "send-reviewed-japanese-segment-once")

        # Clear wipes RAM history
        res = mgr.stop("s1", {"clear": True})
        self.assertEqual(res, {"stopped": True, "cleared": True})
        with self.assertRaises(KeyError):
            mgr.show("s1", t2)
        t3 = mgr.new("s1", {"op_id": str(uuid4()), "text": "秘密三", "confirm_current_text": True}, runner)["turn"]
        for _ in range(50):
            if mgr.show("s1", t3)["status"] == "done":
                break
            time.sleep(0.02)
        self.assertEqual(seen_history[2], ("秘密三", 0))

        # drop_session removes owner completely
        mgr.drop_session("s1")
        with self.assertRaises(KeyError):
            mgr.show("s1", t3)
