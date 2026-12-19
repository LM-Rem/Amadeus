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
from amadeus.reflection import LIMIT, diary, format_diary, generate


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
