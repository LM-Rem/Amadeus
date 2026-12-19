from datetime import datetime
import unittest

from amadeus.core import Chat, Store
from amadeus.episodes import ACK
from amadeus.extraction import ZONE
from amadeus.management import PAGE, page, source_text
from amadeus.providers import Mock


class EpisodeCatalogTests(unittest.TestCase):
    def setUp(self):
        self.store=Store(":memory:")
        self.addCleanup(self.store.db.close)
        self.now=int(datetime(2026,12,19,13,tzinfo=ZONE).timestamp())

    def say(self,text,scope="mock"):
        provider=Mock(0)
        provider.name=scope
        chat=Chat(self.store,provider,"dual",lambda:self.now)
        self.assertEqual(chat.send(text,lambda _:None),"done")
        self.now+=60

    def listings(self,query="",before=None):
        return page(self.store,"mock","kurisu-v3","episodes",query,before)

    def test_partial_normalized_labels_and_source_summary_without_prose(self):
        self.say("经历「ＡＬＰＨＡ_灯」：合成原文内容甲。")
        self.say("经历「北辰」：第二条合成原文。")
        self.say("更正经历「alpha_灯」：更正的原文。")
        self.say("关联经历「北辰」「alpha_灯」：不算一条笔记。")
        self.say("经历「别的模式」：同一个库的分区。","ollama")
        rows=self.listings("ＰＨＡ").rows
        self.assertEqual(len(rows),1)
        item=rows[0]
        first, latest = item.sources
        self.assertIn("合成原文内容甲", source_text(self.store, "mock", first[1]))
        self.assertIn("更正的原文", source_text(self.store, "mock", latest[1]))
        self.assertEqual((item.action,item.value,item.seq),("experience","alpha_灯",3))
        self.assertIn("原始经历 #1",item.text)
        self.assertIn("最新保留记录 #3",item.text)
        self.assertIn("2 条",item.text)
        self.assertNotIn("合成原文内容甲",item.text)
        self.assertNotIn("更正的原文",item.text)
        self.assertNotIn("别的模式",[r.value for r in self.listings().rows])

    def test_after_original_removal_old_correction_does_not_reappear_in_directory(self):
        self.say("经历「北辰」：合成底稿。")
        self.say("更正经历「北辰」：合成更正。")
        self.store.timeline.erase("mock",self.store.timeline.preview("mock",1))
        self.store.timeline.build()
        self.assertFalse(self.listings().rows)
        self.say("经历「北辰」：完全另一段经历。")
        reopened,=self.listings().rows
        self.assertEqual(reopened.seq,3)
        self.assertIn("1 条",reopened.text)
        self.assertNotIn("#2",reopened.text)

    def test_paging_applies_to_grouped_labels_not_each_note(self):
        for number in range(PAGE+2):
            self.say(f"经历「方案{number}」：合成记录。")
        self.say("更正经历「方案0」：这个标签现在排最前。")
        first=self.listings()
        later=self.listings(before=first.older)
        all_names=[r.value for r in first.rows+later.rows]
        self.assertEqual(len(first.rows),PAGE)
        self.assertEqual(len(later.rows),2)
        self.assertEqual(len(set(all_names)),PAGE+2)
        self.assertEqual(all_names.count("方案0"),1)
        self.assertEqual(all_names[0],"方案0")

    def test_excludes_picture_and_unfinished_turns_with_exact_ack(self):
        for key, label, status in (("pic","来自图片","done"),("fail","失败回合","failed")):
            self.store.begin(key,"mock",f"经历「{label}」：合成内容。","kurisu-v3","dual",recorded=self.now)
            self.store.finish(key,ACK["dual"],status,None)
        with self.store.db:
            self.store.db.execute("INSERT INTO pictures(turn,png) VALUES(?,?)",("pic",b"synthetic fixture"))
        self.assertEqual(self.listings().rows,())
