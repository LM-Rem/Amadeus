import copy
import json
import sqlite3
import tempfile
import unittest
from unittest import mock
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from uuid import uuid4

from amadeus.web_replica import ReplicaStore
from amadeus.web_store import WebStore


def op(**fields):
    return {"op_id": str(uuid4()), **fields}


def add(store, title="合成会面", day="2030-05-17"):
    return store.apply("agenda", op(title=title, date=day))["agenda"][0]["id"]


def change(store, target, day, title="合成会面"):
    return store.apply("agenda", op(id=target, title=title, date=day))


def shape(store):
    state = store.state()
    return state["agenda"], state["messages"]


class ReplicaStoreTests(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.cloud_path = Path(root.name) / "cloud.db"
        self.pc_path = Path(root.name) / "pc.db"
        self.clock = {"pc": 1_900_000_000_000, "cloud": 1_900_000_000_000}
        self.pc = self.open(self.pc_path, "pc")
        self.cloud = self.open(self.cloud_path, "cloud")

    def open(self, path, node):
        return ReplicaStore(path, node, clock_ms=lambda: self.clock[node])

    def exchange(self):
        cloud = self.cloud.export(self.pc.received())
        pc = self.pc.export(self.cloud.received())
        self.pc.ingest(cloud)
        self.cloud.ingest(pc)

    def test_two_partitioned_edits_follow_modification_time_not_arrival(self):
        target = add(self.cloud)
        self.exchange()
        self.pc.apply("chat", op(text="我的日程有哪些？"))
        early = self.clock["pc"] + 15 * 60_000
        late = early + 15 * 60_000
        for first, second, expected, early_date in (
                (self.pc, self.cloud, "2030-05-19", "2030-05-18"),
                (self.cloud, self.pc, "2030-05-18", "2030-05-19")):
            self.clock[first.node] = early
            self.clock[second.node] = late
            change(second, target, expected)  # Arrives first in this process despite later saved time.
            change(first, target, early_date)
            self.clock.update(cloud=late, pc=late)
            self.exchange()
            early += 30 * 60_000
            late += 30 * 60_000
            self.assertEqual(expected, self.cloud.state()["agenda"][0]["date"])
            self.assertEqual(shape(self.cloud), shape(self.pc))
            history = self.cloud.history(target)
            self.assertEqual("2030-05-17", history[0]["date"])
            self.assertEqual((first.node, second.node), (history[-2]["node"], history[-1]["node"]))
            self.assertEqual([False] * (len(history) - 1) + [True], [r["current"] for r in history])
            self.assertIn("已修改或撤回", self.pc.state()["messages"][1]["text"])

    def test_same_millisecond_and_rewind_use_deterministic_persisted_hlc(self):
        target = add(self.cloud)
        self.exchange()
        change(self.pc, target, "2030-05-18")
        change(self.cloud, target, "2030-05-19")
        self.exchange()
        self.assertEqual("2030-05-18", self.cloud.state()["agenda"][0]["date"])
        self.assertEqual(shape(self.cloud), shape(self.pc))
        self.clock["cloud"] -= 600_000
        self.cloud = self.open(self.cloud_path, "cloud")
        change(self.cloud, target, "2030-05-20")
        self.assertEqual(1_900_000_000_000, self.cloud.export(2)[0]["modified_ms"])
        self.assertEqual(2, self.cloud.export(2)[0]["counter"])
        self.exchange()
        self.assertEqual("2030-05-20", self.pc.state()["agenda"][0]["date"])

    def test_fast_clock_does_not_poison_healthy_writes_or_lost_ack_replay(self):
        target = add(self.cloud)
        self.exchange()
        self.clock["pc"] += 3_600_000
        change(self.pc, target, "2030-05-30")
        saved = self.pc.export(0)
        self.assertEqual(1, self.cloud.ingest(saved))
        self.assertEqual(1, self.cloud.ingest(saved))
        self.assertEqual(1, self.cloud.quarantined())
        self.assertEqual(1, len(self.cloud.history(target)))
        change(self.cloud, target, "2030-06-01")
        newest = self.cloud.export(1)[0]
        self.assertLess(newest["modified_ms"], saved[0]["modified_ms"])
        self.assertEqual("2030-06-01", self.cloud.state()["agenda"][0]["date"])
        self.cloud = self.open(self.cloud_path, "cloud")
        self.assertEqual(1, self.cloud.quarantined())
        self.assertEqual(1, self.cloud.received())
        self.clock["cloud"] = self.clock["pc"]
        self.assertEqual(0, self.cloud.quarantined())
        self.assertEqual("2030-05-30", self.cloud.state()["agenda"][0]["date"])
        self.assertEqual(3, len(self.cloud.history(target)))
        self.exchange()
        self.assertEqual(shape(self.cloud), shape(self.pc))

    def test_in_process_future_jump_can_stage_local_event(self):
        self.pc._anchor = (self.clock["pc"], 0)
        with mock.patch("amadeus.web_replica.time.monotonic_ns", return_value=1_000_000_000):
            self.clock["pc"] += 3_600_000
            s = self.pc.apply("chat", op(text="超前节点的合成文字"))
            self.assertEqual([], s["messages"])
            self.assertEqual(1, self.pc.quarantined())
            self.clock["pc"] -= 3_600_000
            s = self.pc.apply("chat", op(text="钟校准后的文字"))
            self.assertEqual(2, len(s["messages"]))
            self.assertLess(self.pc.export(1)[0]["modified_ms"], self.pc.export(0)[0]["modified_ms"])
            self.assertTrue(self.pc.export(0)[0]["unstable"])
            self.clock["cloud"] += 3_600_000
            self.exchange()
            self.assertEqual(1, self.cloud.quarantined())
            self.assertEqual(2, len(self.cloud.state()["messages"]))

    def test_same_operation_cross_device_append_exactly_once(self):
        common = op(text="谢谢   ")
        separate = op(text="另一条消息")
        self.cloud.apply("chat", common)
        self.pc.apply("chat", common)
        self.pc.apply("chat", separate)
        self.pc.apply("chat", separate)
        with self.assertRaisesRegex(FileExistsError, "op_conflict"):
            self.pc.apply("chat", dict(common, text="谢谢"))
        self.exchange()
        self.assertEqual(shape(self.pc), shape(self.cloud))
        self.assertEqual(["谢谢", "另一条消息"], [
            m["text"] for m in self.cloud.state()["messages"] if m["role"] == "user"])
        self.assertEqual(4, len(self.cloud.state()["messages"]))

    def test_duplicate_update_preserves_source_to_same_edit(self):
        target = add(self.cloud)
        self.exchange()
        both = op(id=target, title="合成会面", date="2030-05-18")
        self.cloud.apply("agenda", both)
        self.cloud.apply("chat", op(text="我的日程有哪些？"))
        self.pc.apply("agenda", both)
        self.exchange()
        self.assertEqual(2, len(self.cloud.history(target)))
        self.assertIn("2030-05-18", self.pc.state()["messages"][1]["text"])

    def test_same_operation_different_payload_aborts_whole_batch(self):
        both = op(text="甲")
        self.pc.apply("chat", both)
        self.cloud.apply("chat", op(text="批首"))
        self.cloud.apply("chat", dict(both, text="乙"))
        before = self.pc.state()
        with self.assertRaisesRegex(ValueError, "op_conflict"):
            self.pc.ingest(self.cloud.export(0))
        self.assertEqual(0, self.pc.received())
        self.assertEqual(before, self.pc.state())

    def test_out_of_order_duplicate_with_gap_invalid_payload_and_atomicity(self):
        for label in ("甲", "乙", "丙"):
            self.cloud.apply("chat", op(text=label))
        seq1, seq2, seq3 = self.cloud.export(0)
        for batch in ([seq3, seq1], [seq1, {**seq2, "modified_ms": True}], [seq1, seq1 | {"node": "pc"}]):
            with self.assertRaises(ValueError):
                self.pc.ingest(batch)
            self.assertEqual(0, self.pc.received())
        self.assertEqual(3, self.pc.ingest([seq3, seq1, seq2, seq2]))
        before = self.pc.state()
        self.assertEqual(3, self.pc.ingest([seq3, seq1, seq2]))
        self.assertEqual(before, self.pc.state())
        poisoned = copy.deepcopy(seq1)
        poisoned["body"]["answer"] = "different"
        with self.assertRaises(ValueError):
            self.pc.ingest([poisoned])
        self.assertEqual(before, self.pc.state())
        self.assertFalse(self.pc.export(0))

    def test_deletion_is_permanent_both_directions_and_scrubs_logs(self):
        for deleter, editor, title in ((self.cloud, self.pc, "样例一号"), (self.pc, self.cloud, "样例二号")):
            today = "2030-05-17"
            target = add(deleter, title, today)
            self.exchange()
            self.clock[editor.node] += 8 * 60_000
            change(editor, target, "2030-06-20", title)
            editor.apply("chat", op(text="我的日程有哪些？"))
            pending = editor.export(deleter.received())
            old = deleter.export(0)
            self.assertIn(title, json.dumps(pending, ensure_ascii=False))
            deleter.apply("delete", op(id=target))
            self.exchange()
            self.assertEqual(0, len(editor.history(target)))
            self.assertEqual([], editor.state()["agenda"])
            self.assertEqual([], deleter.state()["agenda"])
            self.assertEqual(len(pending), len(editor.export(pending[0]["seq"] - 1)))
            for store in (deleter, editor):
                self.assertNotIn(title, json.dumps(store.export(0), ensure_ascii=False))
                self.assertNotIn(title, json.dumps(store.state(), ensure_ascii=False))
                with closing(sqlite3.connect(store.path)) as db:
                    self.assertNotIn(title, repr(db.execute("SELECT * FROM events").fetchall()))
            deleter.ingest(pending)
            editor.ingest(old)
            self.assertEqual([], editor.rebuild()["agenda"])
            self.assertEqual([], deleter.rebuild()["agenda"])
            with self.assertRaises(KeyError):
                change(editor, target, today)

    def test_scrubbed_page_carries_deleted_subject_before_delete_event(self):
        target = add(self.cloud, "删除的内部标题")
        self.pc.ingest(self.cloud.export(0))
        unrelated = add(self.pc, "不受影响", "2030-01-01")
        self.pc.apply("chat", op(text="我的日程有哪些？"))
        self.cloud.apply("delete", op(id=target))
        redacted = self.cloud.export(0, 1)
        self.assertIsNone(redacted[0]["body"])
        self.assertEqual(1, self.pc.ingest(redacted))
        self.assertEqual([unrelated], [item["id"] for item in self.pc.state()["agenda"]])
        self.assertEqual([], self.pc.history(target))
        self.assertNotIn("删除的内部标题", json.dumps(self.pc.export(0), ensure_ascii=False))
        self.assertIn("撤回", self.pc.state()["messages"][1]["text"])

    def test_backup_projection_rebuild_after_authoritative_withdrawal_replay(self):
        target = add(self.cloud, "将撤回的样例")
        self.exchange()
        self.pc.apply("chat", op(text="我的日程有哪些？"))
        identity = self.pc.identity()
        backup = self.pc_path.with_name("backup.db")
        with closing(sqlite3.connect(self.pc_path)) as db, closing(sqlite3.connect(backup)) as copy_db:
            db.backup(copy_db)
        self.cloud.apply("delete", op(id=target))
        # A recovered file stays outside HTTP while awaiting authoritative proofs.
        recovered = self.open(backup, "pc")
        self.assertEqual(identity, recovered.identity())
        recovered.ingest(self.cloud.export(recovered.received()))
        with closing(sqlite3.connect(backup)) as db, db:
            db.execute("DELETE FROM source_refs")
            db.execute("DELETE FROM tombstones")
        rebuilt = recovered.rebuild()
        self.assertEqual([], rebuilt["agenda"])
        self.assertEqual([], recovered.history(target))
        self.assertIn("撤回", rebuilt["messages"][1]["text"])
        with closing(sqlite3.connect(backup)) as db:
            self.assertEqual(1, db.execute("SELECT COUNT(*) FROM tombstones").fetchone()[0])
            self.assertEqual(1, db.execute("SELECT COUNT(*) FROM source_refs").fetchone()[0])

    def test_dual_delete_keeps_unrelated_and_a_future_delete_still_wins(self):
        target = add(self.cloud, "两端删除")
        self.exchange()
        self.pc.apply("delete", op(id=target))
        self.clock["cloud"] += 30 * 60_000
        self.cloud.apply("delete", op(id=target))
        self.exchange()
        self.assertEqual([], self.pc.state()["agenda"])
        self.assertEqual(1, self.pc.quarantined())
        self.assertEqual(2, self.pc.received())

    def test_concurrent_receipt_and_appends_survive_reopen_without_holes(self):
        common = op(text="并行写同一请求")
        with ThreadPoolExecutor(max_workers=8) as pool:
            shared = [pool.submit(self.open(self.pc_path, "pc").apply, "chat", common)
                      for _ in range(8)]
            different = [pool.submit(self.pc.apply, "chat", op(text=f"消息 {i}"))
                         for i in range(8)]
            for future in shared + different:
                future.result()
        reopened = self.open(self.pc_path, "pc")
        self.assertEqual(self.pc.identity(), reopened.identity())
        self.assertEqual(list(range(1, 10)), [e["seq"] for e in reopened.export(0)])
        self.assertEqual(18, len(reopened.state()["messages"]))
        self.cloud.ingest(reopened.export(0)[::-1])
        self.assertEqual(9, self.cloud.received())
        self.assertEqual(shape(self.pc), shape(self.cloud))

    def test_refuses_old_database_wrong_node_and_unknown_schema(self):
        old = self.pc_path.with_name("w1.db")
        WebStore(old)
        with self.assertRaisesRegex(ValueError, "not_replica_database"):
            self.open(old, "pc")
        with self.assertRaisesRegex(ValueError, "wrong_replica_node"):
            self.open(self.pc_path, "cloud")
        with self.assertRaises(ValueError):
            WebStore(self.pc_path)
        with closing(sqlite3.connect(self.pc_path)) as db:
            db.execute("PRAGMA user_version=99")
        with self.assertRaisesRegex(ValueError, "unsupported_replica_schema"):
            self.open(self.pc_path, "pc")


if __name__ == "__main__":
    unittest.main()

