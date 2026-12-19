import io
import os
from contextlib import redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
import unittest
from unittest.mock import patch

from amadeus.__main__ import memory_command
from amadeus.core import Chat, Refused, Store
from amadeus.episodes import ACK, LINK_ACK, PAGE, connections, entries
from amadeus.providers import Mock
from amadeus.session import Session


class ExperienceTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "sample.sqlite"
        self.store = Store(self.path)
        self.addCleanup(self.store.db.close)
        self.at = 1_790_000_000
        self.chat = Chat(self.store, Mock(0), "dual", clock=lambda: self.at, persona="kurisu-v4")

    def send(self, text, **kwargs):
        out = []
        result = self.chat.send(text, out.append, **kwargs)
        return result, "".join(out)

    def test_timeline_survives_restart_and_preserves_correction(self):
        with patch.object(self.chat.provider, "prepare", side_effect=AssertionError("unexpected model call")):
            self.assertEqual(self.send("经历「北辰A」：完成设计稿"), ("done", ACK["dual"]))
            self.at += 86400
            self.send("经历「北辰a」：完成原型")
            self.at += 86400
            self.send("更正经历「北辰Ａ」：完成的是纸面原型")
        another = Store(self.path)
        self.addCleanup(another.db.close)
        found = entries(another.db, "mock", "北辰A")
        self.assertEqual([row.note.body for row in found], ["完成的是纸面原型", "完成原型", "完成设计稿"])
        self.assertEqual([row.note.correction for row in found], [True, False, False])
        self.assertEqual([row.original.stamp for row in found], [self.at, self.at - 86400, self.at - 172800])
        self.assertEqual(self.store.usage(), (0, 0))

    def test_canonical_source_scope_and_deletion(self):
        self.send("经历「海岸」：源码A")
        self.send("经历「海岸线」：排除我")
        self.store.begin("unlinked", "mock", "经历「海岸」：不是笔记", "kurisu-v4", "dual", recorded=self.at)
        self.store.finish("unlinked", "随便聊聊", "done", None)
        self.store.begin("incomplete", "mock", "经历「海岸」：未完成", "kurisu-v4", "dual", recorded=self.at)
        self.store.finish("incomplete", ACK["dual"], "stopped", None)
        original, = entries(self.store.db, "mock", "海岸")
        self.assertEqual(original.note.body, "源码A")
        self.assertFalse(entries(self.store.db, "ollama", "海岸"))
        self.store.timeline.erase("mock", self.store.timeline.preview("mock", original.original.seq))
        self.assertFalse(entries(self.store.db, "mock", "海岸"))
        self.store.timeline.build()
        self.assertFalse(entries(self.store.db, "mock", "海岸"))

    def test_private_cancelled_and_bad_syntax_do_not_write(self):
        self.chat.toggle_private()
        with self.assertRaisesRegex(Refused, "私密"):
            self.send("经历「北辰」：不存")
        with redirect_stdout(io.StringIO()) as out:
            memory_command(self.chat, "/episode 北辰")
        self.assertIn("不读取", out.getvalue())
        self.chat.toggle_private()
        stop = Event()
        stop.set()
        self.assertEqual(self.send("经历「北辰」：取消", cancelled=stop), ("stopped", ""))
        for text in ("经历「北辰」：", "经历「北 辰」：无效", "更正经历「北辰」：暂无来源"):
            with self.assertRaises(Refused):
                self.send(text)
        self.assertFalse(self.store.recent("mock"))

    def test_normal_conversation_does_not_see_note(self):
        self.send("经历「甲」：仅限我的实验笔记")
        with patch.object(self.chat.provider, "prepare", wraps=self.chat.provider.prepare) as prepare:
            self.send("我们讨论公开课的实验设计")
        self.assertNotIn("仅限我的实验笔记", str(prepare.call_args))
        self.assertFalse(self.store.memory.versions("mock"))
        self.assertFalse(self.store.db.execute("SELECT * FROM impulses WHERE kind != 'study'").fetchall())

    def test_source_pages_and_cli(self):
        for i in range(PAGE + 2):
            self.send(f"经历「北辰」：第{i}笔")
        first = entries(self.store.db, "mock", "北辰")
        second = entries(self.store.db, "mock", "北辰", first[PAGE - 1].original.seq)
        self.assertEqual([row.note.body for row in second], ["第1笔", "第0笔"])
        with redirect_stdout(io.StringIO()) as out, patch("builtins.input", return_value="NEXT"):
            memory_command(self.chat, "/episode 北辰")
        self.assertIn("#1 ", out.getvalue())
        self.assertIn("第0笔", out.getvalue())

    def test_explicit_link_is_bidirectional_but_preserves_user_order(self):
        for q in ("经历「北辰」：做草稿", "经历「港湾」：举行评审"):
            self.send(q)
        with patch.object(self.chat.provider, "prepare", side_effect=AssertionError("unexpected model call")):
            self.assertEqual(self.send("关联经历「北辰」「港湾」：草稿用于评审"),
                             ("done", LINK_ACK["dual"]))
        alpha, = connections(self.store.db, "mock", "北辰")
        beta, = connections(self.store.db, "mock", "港湾")
        self.assertEqual((alpha.other, beta.other, alpha.left, alpha.right), ("港湾", "北辰", "北辰", "港湾"))
        self.assertEqual(alpha.original.seq, beta.original.seq)
        self.assertEqual(alpha.body, "草稿用于评审")
        self.assertFalse(connections(self.store.db, "ollama", "北辰"))
        with patch.object(self.chat.provider, "prepare", wraps=self.chat.provider.prepare) as prepare:
            self.send("讨论评审流程")
        self.assertNotIn(alpha.body, str(prepare.call_args))

    def test_link_requires_two_existing_labels_and_does_not_revive(self):
        self.send("经历「北辰」：旧原文")
        with self.assertRaisesRegex(Refused, "没有「港湾」"):
            self.send("关联经历「北辰」「港湾」：相关")
        with self.assertRaisesRegex(Refused, "两个不同"):
            self.send("关联经历「北辰」「北辰」：相关")
        self.send("经历「港湾」：评审")
        self.send("关联经历「北辰」「港湾」：相关")
        seq = entries(self.store.db, "mock", "北辰")[0].original.seq
        self.store.timeline.erase("mock", self.store.timeline.preview("mock", seq))
        self.assertFalse(connections(self.store.db, "mock", "北辰"))
        self.assertFalse(connections(self.store.db, "mock", "港湾"))
        self.send("经历「北辰」：同名的新原文")
        self.assertFalse(connections(self.store.db, "mock", "港湾"))
        self.send("关联经历「北辰」「港湾」：新的关联")
        new, = connections(self.store.db, "mock", "港湾")
        self.assertEqual(new.body, "新的关联")
        self.store.timeline.erase("mock", self.store.timeline.preview("mock", new.original.seq))
        self.assertFalse(connections(self.store.db, "mock", "北辰"))
        self.assertFalse(connections(self.store.db, "mock", "港湾"))

    @unittest.skipUnless(os.name == "nt", "Windows current-user DPAPI")
    def test_encrypted_restore_recreates_views_without_deleted_links(self):
        self.send("经历「北辰」：北辰原文")
        self.send("经历「港湾」：港湾原文")
        self.send("关联经历「北辰」「港湾」：关联原文")
        self.store.archive.export()
        self.send("更正经历「港湾」：后来补记")
        seq = entries(self.store.db, "mock", "北辰")[0].original.seq
        self.store.timeline.erase("mock", self.store.timeline.preview("mock", seq))
        self.store.db.close()
        self.path.rename(self.path.with_suffix(".old"))
        recovered = Store(self.path, recover=True)
        self.addCleanup(recovered.db.close)
        self.assertFalse(entries(recovered.db, "mock", "北辰"))
        self.assertFalse(connections(recovered.db, "mock", "港湾"))
        self.assertEqual([row.note.body for row in entries(recovered.db, "mock", "港湾")],
                         ["后来补记", "港湾原文"])

    def test_session_respects_private_mode(self):
        session = Session(self.path, Mock(0), persona="kurisu-v4")
        def receive():
            events = []
            while True:
                key, val = session.events.get(timeout=4)
                if key == "ready":
                    return events
                events.append((key, val))
        try:
            receive()
            session.request("send", "经历「北辰」：试作")
            self.assertIn(("line", ACK["dual"]), receive())
            session.request("experiences", ("北辰", None))
            [(kind, (label, rows, links))] = receive()
            self.assertFalse(links)
            self.assertEqual((kind, label, rows[0].note.body), ("experiences", "北辰", "试作"))
            session.request("private")
            receive()
            session.request("experiences", ("北辰", None))
            self.assertEqual(receive(), [("error", "私密模式不可用。")])
        finally:
            session.request("exit")
            session.worker.join(3)
