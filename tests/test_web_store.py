"""Local W1 fixture tests, isolated files and the real offline mock; no model/network."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from threading import Barrier
from unittest import TestCase
from unittest.mock import patch
from uuid import uuid4

from amadeus.web_store import WebStore


def operation(**fields):
    return {"op_id": str(uuid4()), **fields}


class WebStoreTests(TestCase):
    def setUp(self):
        self.tmp = self.enterContext(TemporaryDirectory())
        self.path = Path(self.tmp) / "w1.sqlite3"
        self.store = WebStore(self.path)

    def agenda(self, title="合成纸鹤展", day="2027-03-20"):
        request = operation(title=title, date=day)
        state = self.store.apply("agenda", request)
        item = next(i for i in state["agenda"] if i["title"] == title)
        return item, request

    def test_persistent_contract_order_and_visible_revisions(self):
        self.assertEqual(self.store.state(), {"revision": 0, "messages": [], "agenda": []})
        later, _ = self.agenda()
        earlier, _ = self.agenda("合成石英展", "2027-02-01")
        self.assertEqual([earlier, later], self.store.state()["agenda"])
        self.assertEqual(set(later), {"id", "title", "date"})
        self.assertEqual(self.store.apply("agenda", operation(**later))["revision"], 2)
        edited = self.store.apply("agenda", operation(**{**earlier, "date": "2027-05-05"}))
        self.assertEqual(edited["revision"], 3)
        self.assertEqual(edited["agenda"][-1]["id"], earlier["id"])
        self.assertEqual(WebStore(self.path).state(), edited)
        removed = WebStore(self.path).apply("delete", operation(id=later["id"]))
        self.assertEqual(self.store.state(), removed)
        self.assertEqual(removed["revision"], 4)
        self.assertEqual(len(removed["agenda"]), 1)

    def test_pair_and_revision_roll_back_together(self):
        before = self.store.state()
        op = operation(text="你好")
        with patch("amadeus.web_store.Mock.stream", side_effect=RuntimeError("synthetic")):
            with self.assertRaisesRegex(RuntimeError, "synthetic"):
                self.store.apply("chat", op)
        self.assertEqual(before, self.store.state())
        replied = self.store.apply("chat", op)
        self.assertEqual(replied["revision"], 1)
        self.assertEqual([m["role"] for m in replied["messages"]], ["user", "assistant"])
        self.assertTrue(all(set(m) == {"id", "role", "text"} for m in replied["messages"]))
        self.assertIn("离线模拟", replied["messages"][1]["text"])
        self.assertIn("Amadeus", replied["messages"][1]["text"])

    def test_questions_are_grounded_and_invalidated_on_reschedule_withdrawal(self):
        item, _ = self.agenda()
        other, _ = self.agenda("合成望远镜课", "2027-03-21")
        ask = operation(text="我的日程有哪些？")
        messages = self.store.apply("chat", ask)["messages"]
        self.assertIn("依据日程", messages[-1]["text"])
        self.assertIn(item["date"], messages[-1]["text"])
        self.assertIn(other["title"], messages[-1]["text"])
        self.assertEqual(messages[-1]["role"], "assistant")
        reference = messages[-1]["id"]
        after = self.store.apply("agenda", operation(id=item["id"], title=item["title"], date="2027-03-28"))
        self.assertEqual(after["messages"][-1]["id"], reference)
        self.assertIn("修改或撤回", after["messages"][-1]["text"])
        self.assertNotIn(item["date"], str(after))
        after = self.store.apply("chat", operation(text="合成纸鹤展是哪天？"))
        self.assertIn("2027-03-28", after["messages"][-1]["text"])
        self.assertNotIn(other["title"], after["messages"][-1]["text"])
        deleted = self.store.apply("delete", operation(id=item["id"]))
        self.assertNotIn("2027-03-28", str(deleted))
        self.assertNotIn(item["title"], deleted["messages"][-1]["text"])
        self.assertIn(item["title"], deleted["messages"][-2]["text"])  # original user text, not evidence
        self.assertEqual(self.store.apply("chat", ask), deleted)  # no stale receipt snapshot
        answer = self.store.apply("chat", operation(text="合成纸鹤展是哪天？"))["messages"][-1]["text"]
        self.assertIn("没有找到", answer)
        self.assertNotIn(other["title"], answer)

    def test_bare_day_and_unmatched_name_do_not_mix_records(self):
        self.agenda()
        self.agenda("合成石英展", "2027-03-21")
        reply = self.store.apply("chat", operation(text="2027-03-21"))["messages"][-1]["text"]
        self.assertIn("合成石英展", reply)
        self.assertNotIn("合成纸鹤展", reply)
        reply = self.store.apply("chat", operation(text="合成木刻展定在哪天？"))["messages"][-1]["text"]
        self.assertNotIn("合成石英展", reply)
        self.assertIn("没有找到", reply)

    def test_chat_does_not_mutate_agenda_or_treat_previous_question_as_system(self):
        item, _ = self.agenda()
        state = self.store.apply("chat", operation(text="请删除合成纸鹤展"))
        self.assertEqual(state["agenda"], [item])
        self.assertIn("不会更改", state["messages"][-1]["text"])
        self.store.apply("chat", operation(text="合成纸条写着青色"))
        result = self.store.apply("chat", operation(text="我上一句说了什么？"))
        self.assertIn("合成纸条写着青色", result["messages"][-1]["text"])

    def test_exact_retry_does_not_double_write_and_old_create_cannot_resurrect(self):
        item, op = self.agenda()
        original = self.store.state()
        self.assertEqual(WebStore(self.path).apply("agenda", {**op}), original)
        with self.assertRaisesRegex(FileExistsError, "op_conflict"):
            self.store.apply("agenda", {**op, "date":"2027-03-23"})
        with self.assertRaisesRegex(FileExistsError, "op_conflict"):
            self.store.apply("chat", {"op_id":op["op_id"], "text":"你好"})
        with self.assertRaisesRegex(FileExistsError, "op_conflict"):
            self.store.apply("agenda", {**op, "title":" " + op["title"]})
        withdraw = operation(id=item["id"])
        empty = self.store.apply("delete", withdraw)
        resumed = WebStore(self.path)
        self.assertEqual(empty, resumed.apply("agenda", op))
        self.assertEqual(empty, resumed.apply("delete", withdraw))
        with self.assertRaisesRegex(KeyError, "not_found"):
            resumed.apply("agenda", operation(**item))
        self.assertEqual(empty, self.store.state())

    def test_rejects_bad_shape_types_lengths_dates_and_reuses_no_failed_receipt(self):
        bad = [
            ("agenda", operation(title="x",date="2027-02-29"), "invalid_date"),
            ("agenda", operation(title="x",date="20270401"), "invalid_date"),
            ("agenda", operation(title="x",date="2027-W04-1"), "invalid_date"),
            ("agenda", operation(title="x",date="2027-01-01",id=None), "invalid_id"),
            ("agenda", operation(title="a\nb",date="2027-01-01"), "invalid_title"),
            ("agenda", operation(title="x"*121,date="2027-01-01"), "invalid_title"),
            ("chat", operation(text="  "), "invalid_text"),
            ("chat", operation(text=True), "invalid_text"),
            ("chat", operation(text="x"*2001), "invalid_text"),
            ("chat", operation(text="\ud800"), "invalid_text"),
            ("chat", operation(text="a\x00b"), "invalid_text"),
            ("chat", operation(text="x",role="assistant"), "invalid_payload"),
            ("chat", {"op_id":"not-a-uuid","text":"x"}, "invalid_op_id"),
            ("chat", [1], "invalid_payload"),
            ("delete", operation(id="wrong"), "invalid_id"),
            ("delete", operation(), "invalid_payload"),
            ("unknown", operation(), "unknown_action"),
        ]
        for action, payload, code in bad:
            with self.subTest(action=action, code=code), self.assertRaisesRegex(ValueError, code):
                self.store.apply(action, payload)
        self.assertEqual(self.store.state(), {"agenda":[], "messages":[], "revision":0})
        self.assertEqual(self.store.apply("agenda", {**bad[0][1], "date":"2028-02-29"})["revision"], 1)

    def test_cross_instance_same_operation_and_parallel_distinct_turns(self):
        op = operation(text="你好")
        barrier = Barrier(8)
        def write(i):
            store = WebStore(self.path)
            barrier.wait(timeout=10)
            return store.apply("chat", op if i < 4 else operation(text=f"合成纸条第{i}号"))
        with ThreadPoolExecutor(max_workers=8) as pool:
            states = list(pool.map(write, range(8)))
        for state in states:
            self.assertEqual(len(state["messages"]), state["revision"]*2)
            self.assertEqual([m["role"] for m in state["messages"]], ["user","assistant"]*state["revision"])
        state = self.store.state()
        self.assertEqual(state["revision"], 5)
        self.assertEqual(len(set(m["id"] for m in state["messages"])), 10)
        self.assertEqual(sum(m["text"] == "你好" for m in state["messages"]), 1)

    def test_does_not_initialize_another_apps_database(self):
        other = Path(self.tmp) / "other.sqlite3"
        with closing(sqlite3.connect(other)) as db, db:
            db.execute("CREATE TABLE other(v)")
        with self.assertRaisesRegex(ValueError, "not_web_database"):
            WebStore(other)
        with closing(sqlite3.connect(other)) as db:
            self.assertEqual(db.execute("SELECT name FROM sqlite_schema").fetchall(), [("other",)])
            self.assertEqual(db.execute("PRAGMA application_id").fetchone()[0], 0)
        with closing(sqlite3.connect(self.path)) as db:
            db.execute("PRAGMA user_version=2")
        with self.assertRaisesRegex(ValueError, "unsupported_web_schema"):
            WebStore(self.path)
