import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
import unittest
from unittest.mock import patch

from amadeus.core import Chat, Refused, Store
from amadeus.providers import Mock
from amadeus.reflection import diary
from amadeus.self_view import statements


class ReconsiderTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "views.sqlite"
        self.at = 1790000000
        self.open()

    def open(self, **kwargs):
        self.store = Store(self.path, **kwargs)
        self.addCleanup(self.store.db.close)
        self.chat = Chat(self.store, Mock(0), "dual", clock=lambda: self.at)

    def send(self, text, reply="左がいい。｜左侧合适。"):
        provider = self.chat.provider
        with patch.object(provider, "prepare", wraps=provider.prepare) as p, patch.object(
                provider, "stream", side_effect=lambda _, emit: emit(reply)):
            self.assertEqual(self.chat.send(text, lambda _: None), "done")
        return p.call_args.args[0]

    def view(self):
        return statements(self.store.db, "mock", "kurisu-v3", "展板")

    def test_only_selected_branch(self):
        self.send("问观点「展板」：标题放在哪边？")
        self.send("问观点「展板」：不同问题")
        self.send("复议观点「展板」#1：背景颜色改变了")
        self.send("普通聊天甲")
        self.at += 86400
        req = self.send("复议观点「展板」#1：左侧被挡住了", "右にする。｜改为右侧。")
        self.assertEqual([m["role"] for m in req], ["system", "user"])
        self.assertIn("暂缓判断", req[0]["content"])
        self.assertNotIn("左侧被挡住了", req[0]["content"])
        self.assertIn("左侧合适", req[1]["content"])
        req = self.send("复议观点「展板」#5：遮挡会撤走的说法尚未确认")
        chain = json.loads(req[-1]["content"])["历史判断"]
        self.assertEqual([r["当时回答"] for r in chain], ["左がいい。｜左侧合适。", "右にする。｜改为右侧。"])
        for excluded in ("普通聊天甲", "不同问题", "背景颜色"):
            self.assertNotIn(excluded, str(req))
        plain = self.send("现在说点其他事情")
        self.assertNotIn("遮挡", str(plain))
        self.assertFalse(self.store.memory.versions("mock"))
        self.assertEqual(self.view()[0].inquiry.parent, 5)
        day = diary(self.store.db, "mock", "kurisu-v3", self.at)
        self.assertEqual(day.sources[0].kind, "复议 · 依据 #5")
        timeline = self.store.timeline
        plan = timeline.preview("mock", 5)
        self.assertEqual(len(plan.ids), 2)
        timeline.erase("mock", plan)
        timeline.build()
        self.assertFalse(timeline.find("mock", "遮挡"))
        self.assertEqual([r.source.seq for r in self.view()], [3, 2, 1])
        self.assertFalse(diary(self.store.db, "mock", "kurisu-v3", self.at).sources)

    def test_invalid_sources_private_and_modes(self):
        self.send("问观点「展板」：标题放哪里？")
        self.send("问承诺「展板」：帮我做什么？")
        self.send("普通聊天")
        with patch.object(self.chat.provider, "prepare", side_effect=AssertionError):
            for text in ("复议观点「展板」#2：新线索", "复议观点「内容」#1：新线索", "复议观点「展板」#3：新线索",
                         "复议观点「展板」#9：新线索", "复议观点「展板」#0：缺失", "复议观点「展板」#1：",
                         "复议观点「展板」#9999999999999999999：无效"):
                with self.subTest(text=text), self.assertRaises(Refused):
                    self.chat.send(text, self.fail)
            valid = "复议观点「展板」#1：补充条件"
            self.at -= 1
            with self.assertRaises(Refused):
                self.chat.send(valid, self.fail)
            self.at += 1
            with self.assertRaises(Refused):
                Chat(self.store, self.chat.provider, persona="kurisu-v5").send(valid, self.fail)
            self.chat.toggle_private()
            with self.assertRaises(Refused):
                self.chat.send(valid, self.fail)
            self.chat.toggle_private()
            for scope in ("ollama", "deepseek"):
                with patch.object(self.chat.provider, "name", scope), self.assertRaises(Refused):
                    self.chat.send(valid, self.fail)
            self.store.memory.put("mock", "展板", "测试", self.at)
            self.store.memory.mute("mock", "展板", True)
            with self.assertRaises(Refused):
                self.chat.send(valid, self.fail)
        self.assertEqual(len(self.view()), 2)

    def test_interrupted_and_missing_parent(self):
        self.send("问观点「展板」：怎么排版？")
        self.send("复议观点「展板」#1：新情况")
        stop = Event()
        stop.set()
        self.assertEqual(self.chat.send("复议观点「展板」#2：再补充", self.fail, cancelled=stop), "stopped")
        with self.assertRaises(Refused):
            self.chat.send("复议观点「展板」#3：不应采用", self.fail)
        with self.store.db:
            self.store.db.execute("DELETE FROM quote_links")
        with self.assertRaises(Refused):
            self.chat.send("复议观点「展板」#2：缺少上一层", self.fail)

    @unittest.skipUnless(os.name == "nt", "Windows DPAPI")
    def test_encrypted_restore(self):
        self.send("问观点「展板」：第一版")
        self.send("复议观点「展板」#1：待删除的第二版")
        self.send("问观点「展板」：保留分支")
        self.store.archive.export()
        self.send("复议观点「展板」#2：待删除的第三版")
        self.send("复议观点「展板」#3：保留的修改")
        self.store.timeline.erase("mock", self.store.timeline.preview("mock", 1))
        self.store.db.close()
        self.path.rename(self.path.with_suffix(".old"))
        self.open(recover=True)
        self.store.timeline.build()
        self.assertFalse(self.store.timeline.find("mock", "待删除"))
        self.assertEqual([r.source.seq for r in self.view()], [5, 3])
        self.assertEqual(len(self.store.timeline.preview("mock", 3).ids), 2)
        self.send("复议观点「展板」#5：恢复后继续")
