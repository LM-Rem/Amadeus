import os
from pathlib import Path
from tempfile import TemporaryDirectory
from datetime import datetime
import unittest

from amadeus.core import Chat, Store
from amadeus.extraction import ZONE
from amadeus.management import page, PAGE, source_text
from amadeus.providers import Mock
from amadeus.session import Session


class ProjectionTests(unittest.TestCase):
    def setUp(self):
        self.db = Store(":memory:")
        self.addCleanup(self.db.db.close)
        self.now = int(datetime(2026,12,31,12,tzinfo=ZONE).timestamp())
        self.chat = Chat(self.db, Mock(0), "dual", lambda:self.now)

    def say(self, q):
        self.assertEqual(self.chat.send(q,lambda _:None),"done")
        self.now += 60

    def view(self, section, query="", before=None):
        return page(self.db,"mock","demo",section,query,before)

    def test_facts_scope_revisions_and_rebuild(self):
        self.say("明天有面试")
        self.say("改到下周一")
        self.db.memory.put("ollama","面试","另一个模式",self.now)
        self.db.memory.mute("mock","面试",True)
        rows = self.view("facts","面试").rows
        self.assertEqual(len(rows),2)
        self.assertIn("已暂停",rows[0].text)
        self.assertIn("2027-01-04",rows[0].text)
        self.assertIn("2027-01-01",rows[1].text)
        self.assertIn("至 2026-12-31 12:01",rows[1].text)
        self.assertIn("对话 #1",rows[1].text)
        self.assertEqual(self.view("timeline").turn_count,2)
        self.assertTrue(self.view("timeline","面试").rows)
        self.db.memory.forget("mock","面试")
        self.db.timeline.build()
        self.assertFalse(self.view("facts").rows)
        self.assertFalse(self.view("timeline","面试").rows)
        self.assertEqual(self.view("system").turn_count,0)
        self.assertTrue(self.db.memory.versions("ollama","面试"))

    def test_stable_source_after_delete_and_rebuild(self):
        self.say("经历「北辰」：完成了草稿")
        row, = self.view("episodes").rows
        (_, original), = row.sources
        self.assertIn("完成了草稿", source_text(self.db, "mock", original))
        with self.assertRaises(ValueError):
            source_text(self.db, "ollama", original)
        self.db.timeline.erase("mock", self.db.timeline.preview("mock", 1))
        self.say("经历「北辰」：新计划")
        self.db.timeline.build()
        with self.assertRaises(ValueError):
            source_text(self.db, "mock", original)

    def test_graph_loses_deleted_base_even_on_reuse(self):
        self.say("经历「北辰」：完成了草稿")
        self.say("经历「港湾」：准备答辩")
        self.say("关联经历「北辰」「港湾」：草稿用于答辩")
        edge, = self.view("graph","港湾").rows
        self.assertEqual(edge.value,("北辰","港湾"))
        self.assertIn("#3",edge.text)
        self.assertFalse(page(self.db,"ollama","x","graph").rows)
        self.db.timeline.erase("mock",self.db.timeline.preview("mock",1))
        self.say("经历「北辰」：新计划")
        self.db.timeline.build()
        self.assertFalse(self.view("graph").rows)

    def test_paging_and_private(self):
        for i in range(PAGE+2):
            self.say(f"合成案例{i}")
        self.chat.toggle_private()
        self.say("机密词")
        self.chat.toggle_private()
        first = self.view("timeline","合成")
        second = self.view("timeline","合成",first.older)
        self.assertEqual(len(first.rows),PAGE)
        self.assertEqual([r.seq for r in second.rows],[2,1])
        self.assertIsNone(second.older)
        self.assertFalse(self.view("timeline","机密词").rows)


class ManagementSessionTest(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.s = Session(Path(temp.name)/"test.sqlite",Mock(0))
        self.addCleanup(self.stop)
        self.act()

    def stop(self):
        self.s.request("exit")
        self.s.worker.join(4)
        self.assertFalse(self.s.worker.is_alive())

    def act(self, name=None, value=None):
        if name:
            self.s.request(name,value)
        results = {}
        while True:
            kind, data = self.s.events.get(timeout=5)
            if kind == "ready":
                return results
            self.assertNotEqual(kind,"fatal")
            results[kind]=data

    def test_private_and_stale_delete(self):
        self.act("send","明天有面试")
        source = self.act("center", ("facts",))["center"].rows[0].sources[0][1]
        self.assertIn("明天有面试", self.act("center_source", source)["center_source"])
        key,rows,count,*_ = self.act("detail","面试")["detail"]
        previous = key,tuple(f.revision for f,_ in rows),count
        self.act("send","面试改到后天")
        self.assertIn("error",self.act("forget",previous))
        self.assertEqual(self.act("center")["center"].revision_count,2)
        self.act("private")
        self.assertIn("error", self.act("center_source", source))
        for op,value in [("center",None),("maintenance","BACKUP"),("maintenance","verify")]:
            self.assertIn("error",self.act(op,value))
        self.act("private")
        self.assertFalse(self.act("center")["center"].archived)

    @unittest.skipUnless(os.name=="nt","Windows DPAPI")
    def test_archive_controls(self):
        self.act("send","明天有面试")
        self.assertIn("error",self.act("maintenance","backup"))
        self.assertIn("error",self.act("maintenance","verify"))
        self.assertIn("maintained",self.act("maintenance","BACKUP"))
        self.assertTrue(self.act("center",("system",))["center"].archived)
        self.act("forget","面试")
        self.assertIn("maintained",self.act("maintenance","verify"))
        self.assertIn("maintained",self.act("maintenance","index"))
        self.assertFalse(self.act("center")["center"].rows)
