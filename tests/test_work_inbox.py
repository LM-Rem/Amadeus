"""Test the work inbox with disposable ordinary and private chat."""
from contextlib import closing
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from amadeus import work_inbox as inbox
from amadeus.core import Chat, Refused, Store
from amadeus.providers import Mock


class InboxTest(unittest.TestCase):
    def test_default_off_quiet_persistent_dismiss_opt_out_and_erase(self):
        now = int(datetime(2026, 6, 1, 19).timestamp())
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "fixture.db"
            store = Store(path)
            with closing(store.db):
                chat = Chat(store, Mock(0), clock=lambda: now)
                chat.send("我准备整理一本旅行相册", lambda _: None)
                chat.send("封面选图还没定", lambda _: None)
                self.assertFalse(inbox.inspect(store, "mock", now + 3600).enabled)
                inbox.set_enabled(store, "mock", True)
                self.assertIsNone(inbox.inspect(store, "mock", now).candidate)
                self.assertIsNone(inbox.inspect(store, "mock", now + 3 * 3600).candidate)
                view = inbox.inspect(store, "mock", now + 3600)
                self.assertEqual(view.candidate.sources, (1, 2))
                self.assertFalse(inbox.dismiss(store, "mock", now + 3600, (1,)))
                self.assertTrue(inbox.dismiss(store, "mock", now + 3600, view.token))
            store = Store(path)
            with closing(store.db):
                self.assertTrue(inbox.inspect(store, "mock", now + 3600).enabled)
                self.assertIsNone(inbox.inspect(store, "mock", now + 3600).candidate)
                inbox.set_enabled(store, "mock", False)
                self.assertFalse(inbox.inspect(store, "mock", now + 3600).enabled)
                inbox.set_enabled(store, "mock", True)
                self.assertIsNone(inbox.inspect(store, "mock", now + 3600).candidate)
                store.timeline.erase("mock", store.timeline.preview("mock", 2))
                self.assertEqual(store.db.execute("SELECT count(*) FROM work_inbox_dismissals").fetchone()[0], 0)
                recreated = Chat(store, Mock(0), clock=lambda: now)
                recreated.send("封面选图还没定", lambda _: None)
                new = inbox.inspect(store, "mock", now + 3600)
                self.assertEqual(new.candidate.sources, view.candidate.sources)
                self.assertNotEqual(new.token, view.token)
                self.assertFalse(inbox.dismiss(store, "mock", now + 3600, view.token))
                self.assertTrue(inbox.dismiss(store, "mock", now + 3600, new.token))

    def test_private_and_previous_preference_never_expose_candidate(self):
        now = int(datetime(2026, 6, 1, 12).timestamp())
        with TemporaryDirectory() as tmp:
            store = Store(Path(tmp) / "fixture.db")
            with closing(store.db):
                for func, args in [(inbox.inspect, (now,)), (inbox.dismiss, (now, (1,))), (inbox.set_enabled, (True,))]:
                    with self.assertRaises(Refused):
                        func(store, "mock", *args, private=True)
                self.assertFalse(inbox.inspect(store, "mock", now).enabled)
                chat = Chat(store, Mock(0), clock=lambda: now)
                chat.send("我准备整理一本旅行相册", lambda _: None)
                chat.send("封面选图还没定", lambda _: None)
                inbox.set_enabled(store, "mock", True)
                store.memory.put("mock", "交流偏好", "只倾听", now)
                self.assertIsNone(inbox.inspect(store, "mock", now + 3600).candidate)

