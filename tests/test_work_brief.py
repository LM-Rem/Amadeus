from contextlib import closing
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from amadeus import work_brief
from amadeus.core import Chat, Refused, Store
from amadeus.providers import Mock


class WorkBriefTest(unittest.TestCase):
    def test_revalidate_reschedule_private_and_deleted_source(self):
        a = int(datetime(2026, 12, 19, 13).timestamp())
        with TemporaryDirectory() as tmp:
            store = Store(Path(tmp)/"fixture.sqlite")
            with closing(store.db):
                chat = Chat(store,Mock(0),clock=lambda: a)
                self.assertEqual(chat.send("明天有面试",lambda _:None),"done")
                item, = work_brief.recent(store,"mock",a)
                changes = store.db.total_changes
                draft = work_brief.render(store,"mock",a,item.token)
                self.assertIn(item.due,draft)
                self.assertIn("目标：［填写］",draft)
                self.assertIn(f"修订 #{item.revision}",draft)
                self.assertEqual(changes,store.db.total_changes)
                with self.assertRaises(Refused):
                    work_brief.render(store,"mock",a,item.token,private=True)
                with self.assertRaises(Refused):
                    work_brief.render(store,"deepseek",a,item.token)
                self.assertEqual(chat.send("改到后天",lambda _:None),"done")
                with self.assertRaises(Refused):
                    work_brief.render(store,"mock",a,item.token)
                updated, = work_brief.recent(store,"mock",a)
                self.assertNotEqual(updated.due,item.due)
                store.memory.forget("mock",updated.key)
                with self.assertRaises(Refused):
                    work_brief.render(store,"mock",a,updated.token)


    def test_current_outside_sidebar_projection_and_denials(self):
        a = int(datetime(2026, 12, 19, 13).timestamp())
        wrong_store, store = Store(":memory:"), Store(":memory:")
        with closing(wrong_store.db), closing(store.db):
            chat = Chat(store,Mock(0),clock=lambda: a)
            def send(text):
                self.assertEqual(chat.send(text,lambda _:None),"done")
            send("下周五有「远处」面试")
            far, = work_brief.recent(store,"mock",a)
            for label in ("甲", "乙", "丙"):
                send(f"明天有「{label}」面试")
            self.assertEqual(len(work_brief.recent(store,"mock",a)),3)
            self.assertNotIn(far,work_brief.recent(store,"mock",a))
            before=store.db.total_changes
            self.assertEqual(work_brief.current(store,"mock",a,far.token),far)
            self.assertEqual(store.db.total_changes,before)
            for target,scope,now,token,private in (
                (wrong_store,"mock",a,far.token,False),
                (store,"deepseek",a,far.token,False),
                (store,"mock",a,far.token,True),
                (store,"mock",a,(far.revision,"other-source"),False),
                (store,"mock",a,(True,far.source),False),
                (store,"mock",a,list(far.token),False),
                (store,"mock",10**100,far.token,False),
                (store,"mock",a+90*86400,far.token,False),
            ):
                with self.assertRaises(Refused):
                    work_brief.current(target,scope,now,token,private=private)
            store.memory.mute("mock",far.key,True)
            with self.assertRaises(Refused):
                work_brief.current(store,"mock",a,far.token)
            store.memory.mute("mock",far.key,False)
            self.assertEqual(work_brief.current(store,"mock",a,far.token),far)
            send("「远处」面试取消了")
            with self.assertRaises(Refused):
                work_brief.current(store,"mock",a,far.token)
