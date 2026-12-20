from pathlib import Path
import os
from tempfile import TemporaryDirectory
from threading import Event
import unittest
from unittest.mock import patch

from amadeus.core import Chat, Refused, Store
from amadeus.local import Ollama
from amadeus.persona import pair
from amadeus.providers import Mock
from amadeus.recall import MAX_HITS, parse_query
from amadeus.session import Session
from amadeus.timeline import Timeline


class RecallTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "test.sqlite"
        self.at = 1790000000
        self.open()

    def open(self, **kwargs):
        self.store = Store(self.path, **kwargs)
        self.addCleanup(self.store.db.close)
        self.chat = Chat(self.store, Mock(0), "dual", clock=lambda: self.at)

    def say(self, text):
        out = []
        self.assertEqual(self.chat.send(text, out.append), "done")
        return "".join(out)

    def ask(self, question="上次旅行相册做到哪了？"):
        before = self.store.db.total_changes
        with patch.object(self.chat.provider, "prepare", side_effect=AssertionError("model used")):
            line = self.say(question)
        result = self.chat.recollection
        self.assertEqual(result.text, line)
        self.assertEqual(self.store.db.total_changes, before)
        if self.chat.lang == "dual":
            pair(line)
        return line, [s.seq for s in result.sources]

    def erase(self, seq):
        t = self.store.timeline
        t.erase("mock", t.preview("mock", seq))

    def add(self, key, text, *, state="done", answer="ok", at=None):
        self.store.begin(key, "mock", text, "v3", "zh", recorded=at or self.at)
        self.store.finish(key, answer, state, None)

    def test_query_shapes(self):
        for q in ("上次旅行相册做到哪了？", "旅行相册的进展怎么样了？", "你还记得「旅行相册」吗",
                  "上次我的旅行相册进展到哪了", "旅行相册の進捗は？"):
            self.assertEqual(parse_query(q), ("status", "旅行相册"), q)
        self.assertEqual(parse_query("「ＡＢ计划」最初是什么情况"), ("first", "ab计划"))
        for q in ("我完成了旅行相册", "记得吗？", "问观点「构图」：旅行相册做完了吗？",
                  "你还记得我说过什么吗？", "经历「项目」：旅行相册做完了吗？"):
            self.assertIsNone(parse_query(q))

    def test_reopen_beyond_window_and_correction(self):
        self.say("我准备整理一本旅行相册")
        self.say("封面选图还没定")
        with self.store.db:
            self.store.db.executemany(
                "INSERT INTO turns(id,provider,question,status) VALUES(?,'mock','其他话题','done')",
                ((str(i),) for i in range(510)))
            self.store.db.execute("INSERT INTO episode_time SELECT id,? FROM turns WHERE seq>2", (self.at,))
        self.at += 86400
        self.store.db.close()
        self.open()
        self.assertFalse(self.store.timeline.indexed())
        initial = self.ask()
        self.assertEqual(initial[1], [1, 2])
        self.assertIn("封面选图", initial[0])
        self.assertFalse(self.store.timeline.indexed())
        self.store.timeline.build()
        self.assertEqual(self.ask(), initial)
        self.say("我完成了旅行相册")
        self.assertEqual(self.ask()[1], [513])
        self.say("更正一下，我还没完成旅行相册")
        text, ids = self.ask()
        self.assertIn("更正", text)
        self.assertIn("没做完", text)
        self.assertEqual(ids, [514])
        self.assertEqual(self.ask("旅行相册最初是什么计划？")[1], [1])

    def test_part_delay_completion_and_erasure(self):
        self.say("我准备整理一本旅行相册")
        self.say("封面选图还没定")
        self.say("本来想周末做完，看来得拖到下周了")
        text, ids = self.ask()
        self.assertIn("可能延期", text)
        self.assertEqual(ids, [1, 2, 3])
        self.say("封面选图已经定好了")
        text, ids = self.ask()
        self.assertIn("整个项目是否完成", text)
        self.assertIn(4, ids)
        self.erase(2)
        self.store.timeline.build()
        self.assertEqual(self.ask()[1], [1])
        self.erase(1)
        self.assertEqual(self.ask()[1], [])

    def test_pause_mute_and_withdraw(self):
        self.say("我开始做旅行相册")
        self.say("别再问旅行相册了")
        self.assertFalse(self.ask()[1])
        self.say("可以继续问旅行相册了")
        self.assertEqual(self.ask()[1], [1])
        self.store.memory.put("mock", "旅行相册", "样本", self.at)
        self.store.memory.mute("mock", "旅行相册", True)
        self.assertFalse(self.ask()[1])
        self.store.memory.mute("mock", "旅行相册", False)
        self.say("我撤回关于旅行相册的说法")
        self.assertFalse(self.ask()[1])
        self.say("我完成了旅行相册")
        self.assertEqual(self.ask("旅行相册最初是什么情况？")[1], [5])

    def test_scopes_future_and_unknown(self):
        self.add("stopped", "我完成了旅行相册", state="stopped")
        self.add("future", "我完成了旅行相册", at=self.at + 100)
        self.add("assistant", "你好", answer="我完成了旅行相册")
        self.add("picture", "我完成了旅行相册")
        with self.store.db:
            self.store.db.execute("INSERT INTO pictures(turn,png) VALUES('picture','AA==')")
        self.say("我觉得旅行相册挺有趣")
        self.say("我开始做旅行相册集")
        self.assertFalse(self.ask()[1])
        self.say("我完成了旅行相册")
        self.chat.provider = Ollama()
        self.assertFalse(self.ask()[1])
        self.chat.provider = Mock(0)
        self.chat.toggle_private()
        with self.assertRaises(Refused):
            self.ask()
        self.assertIsNone(self.chat.recollection)
        self.chat.toggle_private()
        with patch.object(self.chat.provider, "name", "deepseek"), self.assertRaises(Refused):
            self.ask()
        stop = Event()
        stop.set()
        self.assertEqual(self.chat.send("旅行相册做完了吗", self.fail, cancelled=stop), "stopped")

    def test_late_arrival_is_not_a_newer_status(self):
        from amadeus.followup import preview
        self.say("今天我完成了旅行相册")
        self.say("昨天我还在做旅行相册")
        self.assertIn("已经完成", self.ask()[0])
        self.assertEqual(self.ask("旅行相册最初是什么情况？")[1], [2])
        self.assertIn("自述日期", self.chat.recollection.notes())
        self.assertIsNone(preview(self.store, "mock", self.at).candidate)
        self.add("late", "我准备整理旅行相册", at=self.at - 86400 * 3)
        self.assertEqual(self.ask()[1], [1])
        self.assertEqual(self.ask("旅行相册最初是什么情况？")[1], [3])
        self.say("更正一下，我还没完成旅行相册")
        self.assertEqual(self.ask()[1], [4])
        self.say("我撤回关于旅行相册的说法")
        self.assertFalse(self.ask()[1])

    def test_cancel_during_uncovered_scan_releases_connection(self):
        from amadeus.timeline import canonical
        self.say("我开始做旅行相册")
        db = self.store.db
        with db:
            db.executemany("INSERT INTO turns(id,provider,question,status) VALUES(?,'mock','合成无关记录','done')",
                           ((str(i),) for i in range(2000)))
            db.execute("INSERT INTO episode_time SELECT id,? FROM turns WHERE seq>1",(self.at,))
        self.store.timeline.prepare_batch(5)
        stop = Event()
        calls = 0
        def normalize(text):
            nonlocal calls
            calls += 1
            if calls==8:
                stop.set()
            return canonical(text)
        db.create_function("episode_normal",1,normalize,deterministic=True)
        self.assertEqual(self.chat.send("旅行相册做完了吗",self.fail,cancelled=stop),"stopped")
        self.assertTrue(stop.is_set())
        self.assertLess(calls,1000)
        self.assertIsNone(self.chat.recollection)
        self.assertIsNone(self.chat.project_focus)
        self.assertEqual(self.ask()[1],[1])
        self.say("我完成了旅行相册")
        self.assertEqual(self.ask()[1],[2002])

    def test_ambiguous_overflow(self):
        for i in range(MAX_HITS + 1):
            self.add(str(i), "我完成了旅行相册")
        self.assertFalse(self.ask()[1])
        self.store.timeline.prepare_batch(MAX_HITS//2)
        self.assertFalse(self.ask()[1])
        self.erase(1)
        self.assertEqual(self.ask()[1],[MAX_HITS+1])

    def test_partial_index_crosses_anchor_control_and_revision_boundaries(self):
        self.say("我开始做旅行相册")
        self.say("封面选图还没定")
        expected = self.ask()
        self.assertEqual(expected[1],[1,2])
        self.assertEqual(self.store.timeline.prepare_batch(1),("running",1))
        self.assertEqual(self.ask(),expected)
        self.say("我完成了旅行相册")
        self.assertEqual(self.ask()[1],[3])
        self.assertEqual(self.ask("旅行相册最初是什么情况？")[1],[1])
        self.say("别再问旅行相册")
        self.assertFalse(self.ask()[1])
        self.say("可以继续问旅行相册")
        self.assertEqual(self.ask()[1],[3])
        self.say("我撤回关于旅行相册的说法")
        self.assertFalse(self.ask()[1])
        self.store.db.close()
        self.open()
        self.assertFalse(self.ask()[1])
        self.assertEqual(self.store.timeline.prepare_batch(1)[0],"ready")
        self.assertFalse(self.ask()[1])

    def test_person_and_place_require_same_current_source(self):
        self.say("昨天我和阿南一起在图书馆完成了旅行相册")
        for q, expected in (("旅行相册是我跟谁一起完成的？", "阿南"), ("旅行相册はどこで作った？", "图书馆")):
            text, ids = self.ask(q)
            self.assertIn(expected, text)
            self.assertEqual(ids, [1])
        self.say("我在家完成了旅行相册")
        self.assertFalse(self.ask("旅行相册和谁做的？")[1])
        self.assertIn("「家」", self.ask("旅行相册在哪儿做的？")[0])
        self.say("更正一下，我还没完成旅行相册")
        self.assertFalse(self.ask("旅行相册在哪儿做的？")[1])

    def test_followups_keep_selected_period(self):
        from amadeus.extraction import day_at
        self.say("我和小云在书房完成了旅行相册")
        original = day_at(self.at).isoformat()
        self.at += 86400
        self.say("我跟小月在公园完成了旅行相册")
        self.ask()
        self.assertIn("小月", self.ask("那是跟谁做的？")[0])
        self.assertEqual(self.ask("那最初呢？")[1], [1])
        self.assertIn("小云", self.ask("誰と作った？")[0])
        self.assertIn("书房", self.ask("那在哪里完成的？")[0])
        self.assertIn(original, self.ask("那是哪天说的？")[0])
        self.assertEqual(self.ask("那后来呢？")[1], [2])
        self.assertIn("公园", self.ask("どこで作った？")[0])

    def test_followup_expiry_and_reused_rowid(self):
        self.say("我在公园完成了旅行相册")
        self.ask()
        self.at += 601
        self.assertFalse(self.ask("那在哪里完成的？")[1])
        self.ask()
        self.erase(1)
        self.add("replacement", "我在公园完成了旅行相册")
        self.assertFalse(self.ask("那在哪里完成的？")[1])
        self.ask()
        self.say("换个话题吧")
        self.assertIsNone(self.chat.project_focus)
        self.ask()
        self.chat.toggle_private()
        self.assertIsNone(self.chat.project_focus)
        self.chat.toggle_private()
        self.ask()
        self.at -= 1
        self.assertFalse(self.ask("那在哪里完成的？")[1])

    def test_explicit_reason_not_inferred(self):
        self.assertIsNone(parse_query("面试为什么取消了？"))
        self.say("展厅要装修")
        self.say("我取消了摄影展")
        self.assertFalse(self.ask("摄影展为什么取消了？")[1])
        self.say("因为展厅维修，所以我取消了摄影展")
        self.assertIn("展厅维修", self.ask("摄影展はなぜ中止した？")[0])
        self.assertFalse(self.ask("摄影展为什么失败了？")[1])
        self.store.timeline.build()
        self.erase(3)
        self.assertFalse(self.ask("摄影展为什么取消了？")[1])

    def test_part_withdrawal(self):
        self.say("我开始做旅行相册")
        self.say("封面选图还没定")
        self.say("我撤回关于封面选图的说法")
        self.assertFalse(self.ask()[1])

    @unittest.skipUnless(os.name == "nt", "Windows DPAPI")
    def test_restore(self):
        self.say("我准备做旅行相册")
        self.store.archive.export()
        self.say("我完成了夜景摄影")
        self.store.timeline.prepare_batch(1)
        self.erase(1)
        self.store.archive.verify()
        self.store.db.close()
        self.path.rename(self.path.with_suffix(".old"))
        self.open(recover=True)
        self.assertEqual(self.store.timeline.preparation(),("absent",0))
        self.store.timeline.build()
        self.assertFalse(self.ask()[1])
        self.assertEqual(self.ask("夜景摄影做完了吗")[1], [2])

    def test_idle_batches_yield_to_private_and_exit_then_resume_on_reopen(self):
        for i in range(5):
            self.add(str(i),f"合成条目{i}")
        self.store.db.close()
        started, release = Event(), Event()
        calls = []
        prepare = Timeline.prepare_batch

        def slow_batch(timeline):
            calls.append(1)
            started.set()
            release.wait(4)
            return prepare(timeline,1)

        def receive(session, expected):
            while True:
                kind, data = session.events.get(timeout=5)
                self.assertNotEqual(kind,"fatal")
                if kind==expected:
                    return data

        with patch("amadeus.timeline.PREPARE_THRESHOLD",5), patch.object(Timeline,"prepare_batch",slow_batch):
            session = Session(self.path,Mock(0),idle_index=True)
            try:
                self.assertTrue(started.wait(4))
                session.request("private")
                release.set()
                self.assertTrue(receive(session,"private"))
                session.request("index_control","resume")
                self.assertIn("私密",receive(session,"error"))
                session.request("send","私密合成条目")
                receive(session,"line")
            finally:
                release.set()
                session.request("exit")
                session.worker.join(5)
            self.assertFalse(session.worker.is_alive())
            self.assertEqual(len(calls),1)
        session = Session(self.path,Mock(0),idle_index=True)
        try:
            self.assertEqual(receive(session,"index_progress"),("ready",5))
        finally:
            session.request("exit")
            session.worker.join(5)
        self.open()
        self.assertTrue(self.store.timeline.indexed())
        self.assertFalse(self.store.timeline.find("mock","私密合成"))

    def test_idle_failure_preserves_chat_and_manual_retry(self):
        self.add("first","我完成了旅行相册")
        self.store.db.close()
        session = Session(self.path,Mock(0))
        def wait(kind):
            while True:
                event, data = session.events.get(timeout=5)
                self.assertNotIn(event, ("fatal","error"))
                if event == kind:
                    return data
        try:
            wait("ready")
            with patch.object(Timeline,"prepare_batch",side_effect=ValueError("synthetic")):
                session.request("index_control","resume")
                self.assertEqual(wait("index_progress")[0],"running")
                self.assertEqual(wait("index_progress")[0],"failed")
            session.request("send","旅行相册做完了吗？")
            self.assertIn("#1",wait("recall_sources"))
            session.request("index_control","resume")
            self.assertEqual(wait("index_progress")[0],"running")
            self.assertEqual(wait("index_progress")[0],"ready")
        finally:
            session.request("exit")
            session.worker.join(5)

    def test_session_sources(self):
        self.say("我准备做旅行相册")
        self.store.db.close()
        session = Session(self.path, Mock(0))
        def receive():
            events = []
            while True:
                kind, value = session.events.get(timeout=5)
                if kind == "ready":
                    return events
                events.append((kind, value))
        try:
            receive()
            session.request("send", "旅行相册做完了吗？")
            [(kind, line), (event, notes)] = receive()
            self.assertEqual((kind, event), ("line", "recall_sources"))
            self.assertIn("旅行相册", line)
            self.assertIn("#1", notes)
            session.request("send", "你好")
            self.assertNotIn("recall_sources", dict(receive()))
        finally:
            session.request("exit")
            session.worker.join(3)
