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

