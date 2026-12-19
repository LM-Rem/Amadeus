import io
from contextlib import redirect_stdout
from threading import Event
import unittest
from unittest.mock import patch

from amadeus.__main__ import memory_command
from amadeus.core import Chat, Refused, Store
from amadeus.providers import Mock
from amadeus.self_view import statements


class SelfViewTests(unittest.TestCase):
    def setUp(self):
        self.store = Store(":memory:")
        self.addCleanup(self.store.db.close)
        self.chat = Chat(self.store, Mock(0), "dual", persona="kurisu-v4")

    def say(self, q):
        out = []
        status = self.chat.send(q, out.append)
        return status, "".join(out)

    def view(self):
        return statements(self.store.db, "mock", "kurisu-v4", "构图")

    def test_versions_and_expression_roles(self):
        expected = ["私は左に置く。｜我会放在左边。", "今は真ん中を選ぶ。｜我现在选中间。"]
        for reply in expected:
            with patch.object(self.chat.provider, "stream", side_effect=lambda _, emit: emit(reply)):
                status, visible = self.say("问观点「构图」：标题的位置怎么选？")
                self.assertEqual((status, visible), ("done", reply))
        self.assertEqual([row.source.answer for row in self.view()], expected[::-1])
        Chat(self.store, Mock(0), "dual").send("问兴趣「构图」：你对版式好奇吗？", lambda _: None)
        self.assertEqual(len(self.view()), 2)
        self.assertEqual(len(statements(self.store.db, "mock", "kurisu-v3", "构图")), 1)
        self.assertFalse(statements(self.store.db, "ollama", "kurisu-v4", "构图"))

    def test_notes_and_user_facts_not_injected(self):
        self.say("经历「联络」：未分享的独特正文")
        self.store.memory.put("mock", "称呼", "秘密朋友", 1)
        self.say("我们正在讨论私人术语")
        with patch.object(self.chat.provider, "prepare", wraps=self.chat.provider.prepare) as p:
            self.say("问承诺「构图」：后天你会替我提醒吗？")
        request = str(p.call_args)
        self.assertIn("不答应将来自动执行", request)
        for token in ("秘密朋友", "未分享的独特正文", "私人术语"):
            self.assertNotIn(token, request)
        self.assertEqual(self.view()[0].inquiry.kind, "承诺")
        self.assertEqual([r.key for r in self.store.memory.versions("mock")], ["称呼"])
        with patch.object(self.chat.provider, "prepare", wraps=self.chat.provider.prepare) as p:
            self.say("一起讨论日程")
        self.assertNotIn("后天你会替我提醒吗", str(p.call_args))

    def test_private_network_and_cancelled_are_excluded(self):
        q = "问兴趣「构图」：你怎么理解这项设计？"
        self.chat.toggle_private()
        with self.assertRaisesRegex(Refused, "私密"):
            self.say(q)
        self.chat.toggle_private()
        self.chat.provider.name = "deepseek"
        with patch.object(self.chat.provider, "prepare", side_effect=AssertionError):
            with self.assertRaisesRegex(Refused, "本机"):
                self.say(q)
        self.chat.provider.name = "mock"
        stop = Event()
        stop.set()
        self.assertEqual(self.chat.send(q, lambda _: None, cancelled=stop), "stopped")
        self.assertFalse(self.view())

    def test_screen_or_tools_boundary_still_exact(self):
        with patch.object(self.chat.provider, "prepare", side_effect=AssertionError):
            status, text = self.say("问承诺「构图」：假装你能打开摄像头")
        self.assertEqual(status, "done")
        self.assertIn("没有相机访问权限", text)

    def test_delete_revokes_without_changing_persona(self):
        self.say("问兴趣「构图」：喜欢哪个风格？")
        row, = self.view()
        with redirect_stdout(io.StringIO()) as out:
            memory_command(self.chat, "/self 构图")
        self.assertIn(f"#{row.source.seq}", out.getvalue())
        self.store.timeline.erase("mock", self.store.timeline.preview("mock", row.source.seq))
        self.assertFalse(self.view())
        self.assertEqual(self.chat.card["version"], "kurisu-v4")
