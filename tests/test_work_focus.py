from contextlib import closing
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from amadeus import work_inbox
from amadeus.core import Chat, Refused, Store
from amadeus.extraction import day_at
from amadeus.providers import Mock


class FocusTest(unittest.TestCase):
    def test_hold_restart_undo_quiet_expiry_and_prune(self):
        store = Store(self.path)
        now = self.now + 3600
        with closing(store.db):
            work_inbox.set_enabled(store,"mock",True)
            self.say(store,"明天有面试")
            card = work_inbox.inspect(store,"mock",now)
            self.assertTrue(card.can_wait_day and card.can_wait_hour)
            with self.assertRaises(Refused):
                work_inbox.defer(store,"mock",now,card.token,"day",private=True)
            self.assertFalse(work_inbox.defer(store,"ollama",now,card.token,"day"))
            self.assertTrue(work_inbox.defer(store,"mock",now,card.token,"day"))
            self.assertFalse(work_inbox.defer(store,"mock",now,card.token,"hour"))
        store = Store(self.path)
        with closing(store.db):
            view = lambda t: work_inbox.inspect(store,"mock",t)
            self.assertFalse(view(now).has_item)
            hold, = view(now).holds
            self.assertEqual(day_at(hold.until).isoformat(),card.agenda.due)
            self.assertEqual(view(self.now+36000).holds,())
            self.assertTrue(work_inbox.defer(store,"mock",now,hold.token,"undo"))
            self.assertEqual(view(now).token,card.token)
            self.assertTrue(work_inbox.defer(store,"mock",now,card.token,"hour"))
            self.assertFalse(work_inbox.defer(store,"mock",now,hold.token,"undo"))
            self.assertFalse(view(now+3599).has_item)
            self.assertEqual(view(now+3600).token,card.token)
            self.assertTrue(work_inbox.defer(store,"mock",now+3600,card.token,"day"))
            today = view(now+86400)
            self.assertEqual(today.token,card.token)
            self.assertFalse(today.can_wait_day)
            self.assertFalse(work_inbox.defer(store,"mock",now+86400,today.token,"day"))
            self.assertTrue(work_inbox.defer(store,"mock",now+86400,today.token,"hour"))
            store.memory.forget("mock","面试")
            self.assertFalse(store.db.execute("SELECT * FROM work_inbox_holds").fetchall())
            self.assertFalse(view(now+86400).has_item)

    def test_pause_survives_revision_and_disable_clears_hold(self):
        store = Store(self.path)
        with closing(store.db):
            work_inbox.set_enabled(store,"mock",True)
            self.say(store,"今天有面试")
            self.say(store,"别再问面试了")
            self.say(store,"面试改到明天")
            now = self.now+3600
            self.assertFalse(work_inbox.inspect(store,"mock",now).has_item)
            self.say(store,"可以继续问面试了",now)
            now += 3600
            card = work_inbox.inspect(store,"mock",now)
            self.assertTrue(work_inbox.defer(store,"mock",now,card.token,"hour"))
            work_inbox.set_enabled(store,"mock",False)
            self.assertFalse(work_inbox.inspect(store,"mock",now).holds)
            work_inbox.set_enabled(store,"mock",True)
            self.assertEqual(work_inbox.inspect(store,"mock",now).token,card.token)

    def test_held_first_three_do_not_block_fourth(self):
        store = Store(self.path)
        with closing(store.db):
            work_inbox.set_enabled(store,"mock",True)
            for key in ("面试","会议","考试","答辩"):
                self.say(store,"明天有"+key)
            now = self.now+3600
            for count in range(4):
                view = work_inbox.inspect(store,"mock",now)
                self.assertEqual(len(view.holds),count)
                self.assertTrue(work_inbox.defer(store,"mock",now,view.token,"day"))
            self.assertFalse(work_inbox.inspect(store,"mock",now).has_item)

    def test_fallback_thread_cannot_bypass_deferred_or_rescheduled_agenda(self):
        store = Store(self.path)
        with closing(store.db):
            work_inbox.set_enabled(store,"mock",True)
            self.say(store,"我准备整理相册")
            self.say(store,"我准备整理面试资料")
            self.say(store,"明天有面试")
            now = self.now+3600
            card = work_inbox.inspect(store,"mock",now)
            self.assertTrue(work_inbox.defer(store,"mock",now,card.token,"day"))
            fallback = work_inbox.inspect(store,"mock",now)
            self.assertEqual(fallback.candidate.topic,"相册")
            self.assertTrue(work_inbox.dismiss(store,"mock",now,fallback.token))
            self.say(store,"面试改到后天",now)
            self.assertFalse(work_inbox.inspect(store,"mock",now+3600).has_item)
            self.say(store,"面试取消了",now+3600)
            self.assertFalse(work_inbox.inspect(store,"mock",now+7200).has_item)

    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "fixture.sqlite"
        self.now = int(datetime(2026, 6, 1, 12).timestamp())

    def say(self, store, question, start=None):
        chat = Chat(store,Mock(0),clock=lambda:self.now if start is None else start)
        self.assertEqual(chat.send(question,lambda _:None),"done")

    def test_revisions_namespace_and_restart(self):
        store = Store(self.path)
        with closing(store.db):
            chat = Chat(store,Mock(0),clock=lambda:self.now)
            chat.send("明天有面试",lambda _:None)
            self.assertFalse(work_inbox.inspect(store,"mock",self.now+3600).has_item)
            work_inbox.set_enabled(store,"mock",True)
            self.assertFalse(work_inbox.inspect(store,"mock",self.now+3599).has_item)
            view=work_inbox.inspect(store,"mock",self.now+3600)
            self.assertTrue(view.has_item)
            self.assertIsNone(view.candidate)
            self.assertEqual(view.token,("agenda",str(view.agenda.revision),view.agenda.source))
            self.assertEqual(view.source_ids,(view.agenda.source,))
            self.assertEqual(view.valid_until,self.now+4500)
            self.assertFalse(work_inbox.dismiss(store,"ollama",self.now+3600,view.token))
            self.assertTrue(work_inbox.dismiss(store,"mock",self.now+3600,view.token))
            self.assertEqual(store.db.execute("SELECT count(*) FROM work_inbox_dismissals").fetchone()[0],0)
        store = Store(self.path)
        with closing(store.db):
            self.assertFalse(work_inbox.inspect(store,"mock",self.now+3600).has_item)
            chat = Chat(store,Mock(0),clock=lambda:self.now)
            chat.send("面试改到今天",lambda _:None)
            updated=work_inbox.inspect(store,"mock",self.now+3600)
            self.assertEqual(updated.agenda.due,day_at(self.now).isoformat())
            self.assertNotEqual(view.token,updated.token)
            self.assertFalse(work_inbox.dismiss(store,"mock",self.now+3600,view.token))
            self.assertTrue(work_inbox.dismiss(store,"mock",self.now+3600,updated.token))
            store.memory.forget("mock","面试")
            self.assertEqual(store.db.execute("SELECT count(*) FROM work_inbox_agenda_dismissals").fetchone()[0],0)

    def test_quiet_cooldown_pause_withdraw_and_private(self):
        store = Store(self.path)
        with closing(store.db):
            work_inbox.set_enabled(store,"mock",True)
            self.say(store,"明天有面试")
            self.assertIsNone(work_inbox.inspect(store,"mock",self.now+36000).agenda)
            with self.assertRaises(Refused):
                work_inbox.inspect(store,"mock",self.now+7200,private=True)
            self.say(store,"聊聊面试的穿着",self.now+3600)
            self.assertIsNone(work_inbox.inspect(store,"mock",self.now+7199).agenda)
            self.assertIsNotNone(work_inbox.inspect(store,"mock",self.now+7200).agenda)
            self.say(store,"别再问面试了",self.now+7200)
            self.assertIsNone(work_inbox.inspect(store,"mock",self.now+10800).agenda)
            self.say(store,"可以继续问面试了",self.now+10800)
            self.assertIsNotNone(work_inbox.inspect(store,"mock",self.now+14400).agenda)
            self.say(store,"我撤回关于面试的说法",self.now+14400)
            self.assertIsNone(work_inbox.inspect(store,"mock",self.now+18000).agenda)

