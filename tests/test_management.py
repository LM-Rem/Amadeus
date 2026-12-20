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

    def test_favorite_tracks_newer_revision_and_context_without_changing_source(self):
        self.say("明天有面试")
        uid = self.view("timeline").rows[0].turn_id
        self.db.timeline.set_favorite("mock",uid,True)
        self.say("面试是哪天")
        self.say("面试改到下周一")
        self.db.memory.mute("mock","面试",True)
        saved, = self.view("favorites","明天").rows
        self.assertIn("有更新",saved.title)
        self.assertIn("提取来源 #1",saved.trails[0].summary)
        self.assertIn("已暂停",saved.trails[0].summary)
        self.assertIn("2027-01-04",saved.trails[0].summary)
        self.assertNotIn("2027-01-04",saved.text)
        context = self.view("timeline").rows[1]
        self.assertIn("关联修订",context.trails[0].summary)
        self.assertEqual(context.trails[0].action,"detail")
        self.db.memory.forget("mock","面试")
        self.db.timeline.build()
        self.assertFalse(self.view("favorites").rows)

    def test_favorite_links_correction_and_both_ends_only_while_anchored(self):
        self.say("经历「星图Ａ」：草稿")
        self.say("经历「港湾」：合成评审")
        self.say("关联经历「星图a」「港湾」：评审草稿")
        self.say("更正经历「星图a」：只有底图")
        for row in self.view("timeline").rows:
            self.db.timeline.set_favorite("mock",row.turn_id,True)
        correction, link, _, original = self.view("favorites").rows
        self.assertIn("后续更正 #4",original.trails[0].summary)
        self.assertFalse(correction.trails[0].changed)
        self.assertEqual([t.key for t in link.trails],["星图a","港湾"])
        self.db.timeline.erase("mock",self.db.timeline.preview("mock",1))
        self.say("经历「星图A」：另起一段")
        self.db.timeline.build()
        for row in self.view("favorites").rows[:2]:
            self.assertFalse(row.trails[0].action)
            self.assertIn("缺少",row.trails[0].summary)

    def test_day_uses_beijing_midnight_and_live_sources(self):
        self.now = int(datetime(2026,12,31,23,59,tzinfo=ZONE).timestamp())
        self.say("合成跨年前")
        self.say("合成跨年后")
        self.assertEqual([r.seq for r in self.view("day","2026-12-31").rows],[1])
        self.assertEqual([r.seq for r in self.view("day","2027-01-01").rows],[2])
        with self.assertRaises(ValueError):
            self.view("day","2027-02-29")
        self.db.timeline.erase("mock",self.db.timeline.preview("mock",2))
        self.assertFalse(self.view("day","2027-01-01").rows)

    def test_favorites_search_before_paging(self):
        for i in range(PAGE+2):
            self.say(f"合成案例{i}")
            uid = self.view("timeline").rows[0].turn_id
            self.db.timeline.set_favorite("mock", uid, True)
        for i in range(PAGE+1):
            self.say(f"合成未收藏{i}")
        first = self.view("favorites","合成")
        self.assertEqual(len(first.rows),PAGE)
        self.assertTrue(all(r.favorite for r in first.rows))
        self.assertEqual([r.seq for r in self.view("favorites","合成",first.older).rows],[2,1])
        self.assertFalse(self.db.timeline.indexed())
        self.assertEqual([r.seq for r in self.view("favorites","案例０").rows],[1])
        self.assertFalse(self.db.timeline.indexed())
        with self.assertRaises(ValueError):
            self.db.timeline.set_favorite("ollama",uid,False)
        self.db.timeline.erase("mock",self.db.timeline.preview("mock",first.rows[0].seq))
        self.db.timeline.build()
        with self.assertRaises(ValueError):
            self.db.timeline.set_favorite("mock",uid,True)
        self.assertNotIn(uid,[r.turn_id for r in self.view("favorites").rows])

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

    def test_favorite_is_explicit_private_safe_and_reversible(self):
        self.act("send","合成星图")
        uid = self.act("center")["center"].rows[0].turn_id
        for _ in range(2):
            result = self.act("favorite",(uid, True, ("favorites","星图",None)))
            self.assertEqual([r.turn_id for r in result["center"].rows],[uid])
        self.act("private")
        self.assertIn("error", self.act("favorite",(uid,False,("favorites",))))
        self.act("private")
        self.assertTrue(self.act("center")["center"].rows[0].favorite)
        self.assertFalse(self.act("favorite",(uid,False,("favorites",)))["center"].rows)
        self.assertEqual(self.act("center")["center"].rows[0].turn_id,uid)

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
