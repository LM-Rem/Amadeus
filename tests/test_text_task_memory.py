"""Text transformations receive only the supplied material, never calendar context."""
import unittest
from datetime import datetime
from types import SimpleNamespace
from threading import Event
from unittest.mock import patch

from amadeus.core import BEIJING, Chat, Refused, Store
from amadeus.providers import Mock


class RecordingMock(Mock):
    def __init__(self):
        super().__init__(0)
        self.requests = []

    def prepare(self, messages):
        self.requests.append(messages)
        return super().prepare(messages)


class TextTaskMemoryTests(unittest.TestCase):
    def setUp(self):
        self.db = Store(":memory:")
        self.addCleanup(self.db.db.close)
        self.model = RecordingMock()
        self.chat = Chat(self.db, self.model, clock=lambda: int(
            datetime(2032, 1, 1, 9, tzinfo=BEIJING).timestamp()))
        self.ask("2032-05-23有「青空」会议")
        self.assertIsNotNone(self.chat.saved)
        self.ask("窗台上的纸风车停了。")  # unrelated raw conversation
        self.model.requests.clear()

    def ask(self, text):
        out = []
        self.assertEqual(self.chat.send(text, out.append), "done")
        return "".join(out)

    def assert_isolated(self, text, *, persistent=True):
        self.model.requests.clear()
        self.ask(text)
        self.assertEqual(len(self.model.requests), 1, text)
        messages = self.model.requests[0]
        self.assertEqual([m["role"] for m in messages], ["system", "user"])
        self.assertEqual(messages[-1]["content"], text)
        self.assertNotIn("2032-05-23", str(messages))
        self.assertNotIn("窗台上的纸风车", str(messages))
        self.assertIsNone(self.chat.saved)
        self.assertIsNone(self.chat.recollection)
        row = self.db.db.execute("SELECT id FROM turns WHERE question=? ORDER BY seq DESC LIMIT 1",
                                 (text,)).fetchone()
        if persistent:
            self.assertIsNotNone(row)
            self.assertFalse(self.db.memory.dependencies(row[0]))
            for table, column in (("quote_links", "child"), ("impulses", "turn")):
                self.assertFalse(self.db.db.execute(f"SELECT * FROM {table} WHERE {column}=?", row).fetchone())
        else:
            self.assertIsNone(row)

    def test_zh_transform_and_creation(self):
        for q in ("请将“青空的会议何时开始？”译为英语。",
                  "帮我润色下面这句话：青空的会议改时间了吗？",
                  "请用「青空的会议」写一则微型小说。",
                  "写一段独白，人物在等待青空的会议。",
                  "概括以下段落：青空的会议可能延期。",
                  "可以帮我把『谢谢！上次青空的会议几号』转述给文中的旁白吗？"):
            with self.subTest(q=q):
                self.assert_isolated(q)

    def test_ja_transform_and_creation_regardless_of_ui_language(self):
        for q in ("「青空との会議はいつですか」を英語に訳してください。",
                  "「青空が会議を変更した」という文章を添削して。",
                  "青空との会議を題材に短編を書いてください。",
                  "『青空の会議』をテーマに台詞を一行考えて。",
                  "次の一文を英訳してください：青空との会議はいつ？"):
            with self.subTest(q=q):
                self.assert_isolated(q)

    def test_declarative_calendar_and_normal_chat_are_not_text_tasks(self):
        self.assertIn("2032-05-23", self.ask("青空的会议是哪天？"))
        self.assertEqual(self.model.requests, [])
        self.ask("我昨天读了一本小说。")
        self.assertGreater(len(self.model.requests[-1]), 2)
        self.ask("2032-06-04有「翻译组」会议")
        self.assertIsNotNone(self.chat.saved)
        self.assertIn("2032-06-04", self.ask("翻译组的会议是哪天？"))

    def test_private_and_withdrawal_remain_isolated(self):
        self.assertGreater(self.db.memory.forget("mock", "会议-青空"), 0)
        self.chat.toggle_private()
        self.ask("私密的青色便签")
        self.assert_isolated("将「青空的会议在哪天」改写成疑问句。", persistent=False)
        self.assertNotIn("青色便签", str(self.model.requests[-1]))
        self.chat.toggle_private()
        self.assert_isolated("总结以下文字：我想问青空会议的日期。")
        self.assertNotIn("2032-05-23", self.ask("青空的会议是哪天？"))

    def test_no_memory_reads_extraction_or_local_shortcuts(self):
        q = "请翻译以下内容：谢谢！我明天有「海边」会议。"
        from contextlib import ExitStack
        with ExitStack() as stack:
            for name in ("followup_intent", "parse_query", "parse_experience", "history_reply",
                         "render", "extract", "grounded_reply", "signal", "self_view.parse"):
                stack.enter_context(patch("amadeus.core." + name, side_effect=AssertionError(name)))
            for name in ("events", "context", "recall", "automatic"):
                stack.enter_context(patch.object(self.db.memory, name, side_effect=AssertionError(name)))
            self.chat.project_focus = SimpleNamespace(topic="旧主题")
            self.assert_isolated(q)
        self.assertIsNone(self.chat.project_focus)

    def test_cancelled_text_task_and_private_provider_gates(self):
        flag = Event()
        flag.set()
        self.assertEqual(self.chat.send("请润色这句话：青空的会议。", lambda _: None,
                                        cancelled=flag), "stopped")
        self.assertIsNone(self.chat.saved)
        self.chat.toggle_private()
        self.model.name = "ollama"
        with self.assertRaises(Refused):
            self.ask("请翻译这句话：青空的会议。")
