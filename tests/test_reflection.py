from datetime import datetime, timedelta
from contextlib import redirect_stdout
import io
import json
from threading import Event
import unittest
from unittest.mock import patch

from amadeus.__main__ import memory_command
from amadeus.core import Chat, Refused, Store
from amadeus.local import Ollama, GEMMA
from amadeus.extraction import ZONE
from amadeus.providers import Mock
from amadeus.reflection import LIMIT, diary, diary_source, format_diary, generate


class DiaryTests(unittest.TestCase):
    def setUp(self):
        self.store = Store(":memory:")
        self.addCleanup(self.store.db.close)
        self.now = int(datetime(2026, 12, 19, 0, 5, tzinfo=ZONE).timestamp())
        self.chat = Chat(self.store, Mock(0), "dual", clock=lambda: self.now, persona="kurisu-v4")

    def send(self, question, result=None):
        if result:
            with patch.object(self.chat.provider, "stream", side_effect=lambda _, out: out(result)):
                self.assertEqual(self.chat.send(question, lambda _: None), "done")
        else:
            self.assertEqual(self.chat.send(question, lambda _: None), "done")

    def view(self, anchor=None, card="kurisu-v4"):
        return diary(self.store.db, "mock", card, self.now, anchor)

    def test_date_and_provider_and_private_bounds(self):
        self.send("经历「北辰」：午夜后的记录")
        self.now -= int(timedelta(minutes=8).total_seconds())
        self.send("经历「北辰」：午夜前的记录")
        self.assertEqual([s.excerpt for s in self.view().sources], ["午夜前的记录"])
        self.now += 480
        self.send("讨论普通对话，不纳入日记")
        self.chat.toggle_private()
        self.send("仅私密模拟对话")
        with redirect_stdout(io.StringIO()) as out:
            memory_command(self.chat, "/diary")
        self.chat.toggle_private()
        self.assertIn("不读取", out.getvalue())
        today = self.view()
        self.assertEqual([s.excerpt for s in today.sources], ["午夜后的记录"])
        self.assertEqual([s.excerpt for s in self.view("2026-12-18").sources], ["午夜前的记录"])
        self.assertFalse(diary(self.store.db, "ollama", "kurisu-v4", self.now).sources)
        with self.assertRaises(ValueError):
            diary(self.store.db, "deepseek", "kurisu-v4", self.now)
        with self.assertRaises(ValueError):
            self.view("9999-12-31")

    def test_cited_observations_and_candidates_recompute(self):
        self.send("经历「北辰」：完成原型")
        self.send("更正经历「北辰」：只是设计稿")
        self.send("问观点「构图」：标题怎么放？", "左かな。｜我选左边。")
        self.send("问观点「构图」：标题怎么放？", "真ん中かな。｜我选中间。")
        self.send("问承诺「构图」：下次讨论什么？", "比較したいな。｜我想比较两版。")
        before = self.store.db.total_changes
        result = self.view()
        self.assertEqual(before, self.store.db.total_changes, "diary must be read-only")
        self.assertEqual(result.observations[0].sources, (4, 3))
        self.assertEqual({x.sources for x in result.candidates}, {(2,), (5,)})
        self.assertIn("未创建任务", format_diary(result))
        self.assertIn("我选中间。", format_diary(result))
        self.assertNotIn("真ん中かな", format_diary(result))
        self.assertFalse(self.view(card="kurisu-v3").observations)
        self.store.timeline.erase("mock", self.store.timeline.preview("mock", 4))
        self.assertFalse(self.view().observations)
        self.store.timeline.erase("mock", self.store.timeline.preview("mock", 2))
        self.assertEqual([r.sources for r in self.view().candidates], [(5,)])

    def test_cross_day_same_question_only(self):
        q = "问观点「布局」：标题放哪里？"
        self.send(q, "左かな。｜旧建议靠左。")
        self.send("问观点「布局」：正文呢？", "右かな。｜正文靠右。")
        self.now += 86400
        self.send(q, "真ん中かな。｜居中。")
        self.assertFalse(self.view("2026-12-19").comparisons)
        result = self.view()
        self.assertEqual(result.comparisons[0].sources, (3, 1))
        self.assertIn("旧建议靠左", format_diary(result))
        self.assertNotIn("正文靠右", format_diary(result))
        self.assertEqual([s.seq for s in result.sources], [3])
        self.assertFalse(self.view(card="kurisu-v3").comparisons)
        self.now += 86400
        self.send(q, "真ん中かな。｜居中。")
        self.assertFalse(self.view().comparisons)
        self.store.timeline.erase("mock", self.store.timeline.preview("mock", 1))
        self.store.timeline.build()
        self.assertFalse(self.view("2026-12-20").comparisons)

    def test_local_draft_is_source_limited_and_not_stored(self):
        self.send("经历「北辰」：画完草稿")
        self.send("经历「北辰」：增加标注")
        self.send("只存在于普通聊天的独特原文")
        provider = Ollama(GEMMA)
        result = self.view()
        stop = Event()
        observed = []
        def stream(body, emit):
            observed.append(json.loads(body))
            emit("草稿と注記を見比べたい。[#1][#2]｜我想对照草稿和标注。[#1][#2]")
        before = self.store.db.total_changes
        with patch.object(provider, "stream", side_effect=stream):
            draft = generate(result, provider, stop)
        self.assertEqual(self.store.db.total_changes, before)
        self.assertEqual([s.seq for s in draft.sources], [1, 2])
        self.assertEqual(observed[0]["model"], GEMMA)
        self.assertIn("只存在于普通聊天", self.store.recent("mock")[-1][0])
        self.assertNotIn("只存在于普通聊天", str(observed))

    def test_draft_rejects_bad_citations_skips_cancel_and_never_uses_mock(self):
        self.send("经历「北辰」：画完草稿")
        provider, stop, result = Ollama(GEMMA), Event(), self.view()
        for reply in ("見直したい。｜想复查。",
                      "見直したい。[#99]｜想复查。[#99]",
                      "見直したい。[#1][#2]｜想复查。[#2][#1]"):
            with self.subTest(reply=reply), self.assertRaisesRegex(Refused, "来源编号"), patch.object(
                    provider, "stream", side_effect=lambda _, emit: emit(reply)):
                generate(result, provider, stop)
        with patch.object(provider, "prepare", side_effect=AssertionError):
            stop.set()
            self.assertIsNone(generate(result, provider, stop))
        with self.assertRaisesRegex(Refused, "本机 Gemma"):
            generate(result, Mock(), stop)

    def test_paused_diary_sources_never_reach_preview_or_reflection(self):
        q = "问观点「北辰」：看哪张图？"
        self.send("经历「北辰」：可补充的初始记录")
        self.send(q, "昔の図。｜暂停主题的旧观点。")
        self.now += 86400
        self.send("更正经历「北辰」：暂停主题的更正")
        self.send(q, "一枚目。｜暂停主题的当日观点一。")
        self.send(q, "二枚目。｜暂停主题的当日观点二。")
        self.send("问承诺「北辰」：下次讨论什么？", "絵を比べたい。｜承诺专属合成原话。")
        self.send("经历「远山」：可见旁支的记录")
        initial = self.view()
        self.assertTrue(initial.observations and initial.candidates and initial.comparisons)
        commitment = next(s for s in initial.sources if s.kind == "承诺提案")

        memory = self.store.memory
        memory.put("mock", "北辰", "合成主题", self.now)
        memory.mute("mock", "北辰", True)
        before = self.store.db.total_changes
        paused = self.view()
        self.assertEqual([s.label for s in paused.sources], ["远山"])
        self.assertFalse(paused.truncated)
        self.assertEqual((paused.observations, paused.candidates, paused.comparisons), ((), (), ()))
        self.assertNotIn("北辰", format_diary(paused))
        with self.assertRaisesRegex(ValueError, "暂停"):
            diary_source(self.store, "mock", "kurisu-v4", self.now,
                         str(paused.day), commitment.turn_id)
        unrelated, = paused.sources
        self.assertIn("可见旁支", diary_source(self.store, "mock", "kurisu-v4", self.now,
                                               str(paused.day), unrelated.turn_id))
        sent = []
        provider = Ollama(GEMMA)

        def stream(body, emit):
            sent.append(json.loads(body))
            emit("記録を確認する。[#7]｜可核对这条记录。[#7]")

        with patch.object(provider, "stream", side_effect=stream):
            draft = generate(paused, provider, Event())
        self.assertEqual(draft.sources, (unrelated,))
        self.assertEqual(json.loads(sent[0]["messages"][-1]["content"]), [
            {"编号": "[#7]", "类型": "经历", "标签": "远山", "节选": "可见旁支的记录"}])
        self.assertEqual(self.store.db.total_changes, before)
        # A diary is an eligible projection; explicit raw history is retained.
        self.assertTrue(self.store.timeline.find("mock", "承诺专属合成原话"))

        memory.mute("mock", "北辰", False)
        self.assertEqual(self.view(), initial)
        self.assertIn("承诺专属合成原话", diary_source(self.store, "mock", "kurisu-v4", self.now,
                                                       str(initial.day), commitment.turn_id))
        memory.mute("mock", "北辰", True)
        self.store.timeline.erase("mock", self.store.timeline.preview("mock", commitment.seq))
        memory.mute("mock", "北辰", False)
        self.assertNotIn(commitment.turn_id, [s.turn_id for s in self.view().sources])
        self.assertFalse(self.store.timeline.find("mock", "承诺专属合成原话"))
        with self.assertRaises(ValueError):
            diary_source(self.store, "mock", "kurisu-v4", self.now,
                         str(initial.day), commitment.turn_id)

    def test_paused_rows_do_not_consume_daily_capacity_or_cross_scope(self):
        self.send("经历「远山」：早些时候、仍可用的经历")
        for i in range(LIMIT + 2):
            self.send(f"经历「北辰」：暂停的合成记录{i}")

        class LocalFixture(Mock):
            name = "ollama"

        other = Chat(self.store, LocalFixture(0), "dual", clock=lambda: self.now)
        self.assertEqual(other.send("经历「北辰」：独立范围仍可查看", lambda _: None), "done")
        memory = self.store.memory
        memory.put("mock", "北辰", "仅暂停模拟范围", self.now)
        memory.mute("mock", "北辰", True)
        result = self.view()
        self.assertEqual([s.label for s in result.sources], ["远山"])
        self.assertFalse(result.truncated)
        self.assertEqual([s.excerpt for s in diary(self.store.db, "ollama", "kurisu-v3", self.now).sources],
                         ["独立范围仍可查看"])

    def test_limits_and_no_fabricated_entries(self):
        self.assertIn("没有可用的来源", format_diary(self.view()))
        for i in range(LIMIT + 2):
            self.send(f"经历「北辰」：记录{i}")
        result = self.view()
        self.assertTrue(result.truncated)
        self.assertEqual(len(result.sources), LIMIT)
        self.assertEqual(result.sources[0].seq, LIMIT + 2)
        self.assertFalse(result.observations)
        self.assertFalse(result.candidates)
