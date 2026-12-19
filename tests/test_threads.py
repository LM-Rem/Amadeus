import io
import os
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory

from amadeus.__main__ import memory_command
from amadeus.core import Chat, Store
from amadeus.providers import Mock
from amadeus.session import Session
from amadeus.threads import WINDOW, detect, format_threads, review_threads


class ThreadTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "sample.sqlite"
        self.open_store()
        self.now = 1790000000

    def open_store(self, **kwargs):
        self.store = Store(self.path, **kwargs)
        self.addCleanup(self.store.db.close)
        self.chat = Chat(self.store, Mock(0), "dual", clock=lambda: self.now)

    def send(self, text):
        self.assertEqual(self.chat.send(text, lambda _: None), "done")

    def view(self):
        return review_threads(self.store.db, "mock", self.now)

    def test_across_sessions_and_correction(self):
        self.send("昨天我开始做北辰原型了。")
        self.now += 86400
        self.store.db.close()
        self.open_store()
        self.send("因为材料到了，所以我完成了北辰原型。")
        self.send("我估计北辰原型可能需要重做")
        self.send("我觉得北辰原型挺有趣")
        items = self.view()["北辰原型"]
        self.assertEqual([x.report.kind for x in items], ["评价", "推测", "自述", "自述"])
        self.assertEqual(items[2].stamp - items[3].stamp, 86400)
        self.assertNotIn("可跟进", format_threads(self.view()))
        self.send("更正一下，我还没完成北辰原型")
        self.send("我猜北辰原型可能失败")
        self.assertIn("依据 #5", format_threads(self.view()))
        self.send("我撤回关于北辰原型的说法")
        self.assertEqual([x.seq for x in self.view()["北辰原型"]], [7])
        self.send("北辰原型开始了")
        self.assertIn("依据 #8", format_threads(self.view()))

    def test_no_guessing(self):
        for text in ("我刚做完了北辰原型", "我把北辰原型做完了", "我还在做北辰原型", "我正在做北辰原型"):
            self.assertEqual(detect(text).topic, "北辰原型")
        self.assertEqual(detect("我觉得北辰原型可能完成了").kind, "推测")
        for text in ("我没有完成北辰原型", "如果北辰原型完成了", "北辰原型完成了吗？",
                     "要是北辰原型完成了", "北辰原型快完成了", "我明天完成了北辰原型",
                     "我打算做北辰原型但取消了",
                     "听说北辰原型完成了", "经历「北辰」：我完成了北辰原型",
                     "北辰原型可能完成了", "他说我完成了北辰原型", "我完成了北辰原型。才怪！"):
            self.assertIsNone(detect(text), text)
        self.assertEqual(detect("我提交了ＡＢ方案").topic, "ab方案")

    def test_synthetic_project_variants(self):
        for project, issue, part in (("自动浇花器", "水泵没反应", "定时模块"),
                                     ("便携音箱", "喇叭不出声", "蓝牙连接"),
                                     ("阅读工具", "文档打不开", "全文搜索")):
            with self.subTest(project=project):
                for line in (f"前几天我拿到了配件，准备做一个{project}。", issue,
                             "我本来以为是设备坏了，差点重新买一套。",
                             "后来才发现是版本不对。",
                             f"现在已经能用了，但{part}还没解决。",
                             "原本计划周三交付，估计要推迟到月底。"):
                    self.send(line)
                items = self.view()[project]
                self.assertEqual(len(items), 6)
                self.assertEqual(items[0].report.kind, "预计延期（未确认）")
                self.assertIsNone(items[0].report.pending)
                self.assertEqual(items[1].report.part, part)
                self.assertIn("部分进展", items[1].report.kind)
                self.assertEqual(items[2].report.kind, "后续发现")
                self.assertIn("险些", items[3].report.kind)
                self.assertTrue(all(i.report.anchor == items[-1].seq for i in items[:-1]))
                self.assertIn(f"「{part}」现在", format_threads(self.view()))
                self.send("终于全部做完了")
                self.assertNotIn("可跟进", format_threads(self.view()))

    def test_no_link_across_breaks(self):
        self.send("终于全部做完了")
        self.assertFalse(self.view())
        for interruption in ("晚上吃什么？", "我以为设备坏了吗？", "如果电机没反应",
                             "听说水泵没反应", "我完成了别的项目"):
            self.send("我准备做植物架")
            self.send(interruption)
            self.send("电机没反应")
        self.assertTrue(all(not i.report.anchor for i in self.view()["植物架"]))
        self.send("我准备做自动窗帘")
        self.now += 901
        self.send("电机没反应")
        self.assertEqual(len(self.view()["自动窗帘"]), 1)

    def test_project_switch_and_withdrawal(self):
        self.send("我开始做植物架")
        self.send("我准备写一个日历工具")
        self.send("启动时报错")
        self.assertEqual(len(self.view()["植物架"]), 1)
        self.assertEqual(len(self.view()["日历工具"]), 2)
        self.send("我撤回关于日历工具的说法")
        self.send("启动时报错")
        self.assertEqual([i.seq for i in self.view()["日历工具"]], [4])

    def test_deleted_middle_breaks_chain(self):
        self.send("我准备做自动窗帘")
        self.send("电机没反应")
        self.send("我还以为是开关坏了")
        self.assertEqual(len(self.view()["自动窗帘"]), 3)
        timeline = self.store.timeline
        timeline.erase("mock", timeline.preview("mock", 2))
        timeline.build()
        self.assertEqual(len(self.view()["自动窗帘"]), 1)
        timeline.erase("mock", timeline.preview("mock", 1))
        self.assertFalse(self.view())

    def test_private_and_scopes(self):
        self.send("我准备做北辰原型")
        self.chat.toggle_private()
        self.send("我完成了保密实验")
        with redirect_stdout(io.StringIO()) as out:
            memory_command(self.chat, "/threads")
        self.assertIn("不读取", out.getvalue())
        self.chat.toggle_private()
        self.assertFalse(review_threads(self.store.db, "ollama", self.now))
        with self.assertRaises(ValueError):
            review_threads(self.store.db, "deepseek", self.now)
        self.assertFalse(review_threads(self.store.db, "mock", self.now - 1))
        count = self.store.db.total_changes
        with redirect_stdout(io.StringIO()) as out:
            memory_command(self.chat, "/threads")
        self.assertIn("北辰原型", out.getvalue())
        self.assertNotIn("保密", out.getvalue())
        self.assertEqual(self.store.db.total_changes, count)

    def test_filtered_and_bounded(self):
        self.send("我准备做旧版原型")
        for i in range(WINDOW):
            self.store.begin(str(i), "mock", "你好", "v3", "zh", recorded=self.now)
            self.store.finish(str(i), "我完成了角色实验", "done", None)
        self.store.begin("stop", "mock", "我完成了中断实验", "v3", "zh", recorded=self.now)
        self.store.finish("stop", "", "stopped", None)
        self.assertFalse(self.view())

    def test_delete_rebuild(self):
        self.send("我完成了北辰原型")
        seq = self.view()["北辰原型"][0].seq
        timeline = self.store.timeline
        timeline.erase("mock", timeline.preview("mock", seq))
        timeline.build()
        self.assertFalse(self.view())

    @unittest.skipUnless(os.name == "nt", "Windows DPAPI")
    def test_restore(self):
        self.send("我完成了对照实验")
        self.store.archive.export()
        self.send("我完成了保留实验")
        timeline = self.store.timeline
        timeline.erase("mock", timeline.preview("mock", 1))
        self.store.db.close()
        self.path.rename(self.path.with_suffix(".old"))
        self.open_store(recover=True)
        self.assertEqual(list(self.view()), ["保留实验"])

    def test_desktop(self):
        session = Session(self.path, Mock(0))
        def receive():
            events = []
            while True:
                event = session.events.get(timeout=5)
                if event[0] == "ready":
                    return events
                events.append(event)
        try:
            receive()
            session.request("send", "我完成了北辰原型")
            receive()
            session.request("threads")
            self.assertIn("北辰原型", receive()[0][1])
            session.request("private")
            receive()
            session.request("threads")
            self.assertEqual(receive()[0][0], "error")
        finally:
            session.request("exit")
            session.worker.join(3)
