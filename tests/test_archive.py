from datetime import datetime, timedelta, timezone
import os
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from amadeus.archive import ArchiveError, digest
from amadeus.core import Chat, Refused, Store, cli_store
from amadeus.providers import Mock
from amadeus.review import review


@unittest.skipUnless(os.name == "nt", "Windows current-user DPAPI")
class ArchiveTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "fixture.sqlite"
        self.journal = Path(str(self.path) + ".backups") / "changes.sqlite3"

    def lose_main(self):
        # Retain the synthetic database for checking rejection of stale copies.
        self.path.rename(self.path.with_suffix(".original"))

    def say(self, chat, question):
        self.assertEqual(chat.send(question, lambda _: None), "done")

    def test_favorites_follow_deletion_and_unstar_across_restore(self):
        with cli_store(self.path) as store:
            chat = Chat(store, Mock(0), "dual")
            for q in ("合成星图", "合成轨迹", "合成星云"):
                self.say(chat, q)
            a,b,c = [r[0] for r in store.db.execute("SELECT id FROM turns ORDER BY seq")]
            store.timeline.set_favorite("mock",a,True)
            store.timeline.set_favorite("mock",b,True)
            store.archive.export()
            store.timeline.erase("mock",store.timeline.preview("mock",1))
            store.timeline.set_favorite("mock",b,False)
            store.timeline.set_favorite("mock",c,True)
            store.archive.verify()
        self.lose_main()
        with cli_store(self.path,recover=True) as restored:
            restored.timeline.build()
            self.assertFalse(restored.timeline.find("mock","星图"))
            self.assertTrue(restored.timeline.find("mock","轨迹"))
            self.assertEqual([e.question for e in restored.timeline.find("mock","合成",favorites=True)],
                             ["合成星云"])

    def test_recovery_after_corrections_deletion_and_new_billing(self):
        with cli_store(self.path) as store:
            # A fixed Thursday keeps "tomorrow" and "next Monday" distinct.
            thursday = datetime(2026, 12, 17, 10, tzinfo=timezone(timedelta(hours=8)))
            chat = Chat(store, Mock(0), "dual", clock=thursday.timestamp)
            self.say(chat, "明天有面试")
            self.say(chat, "我喜欢咖啡")
            self.say(chat, "咖啡")
            self.assertTrue(store.timeline.find("mock","咖啡"))
            store.memory.put("ollama", "咖啡", "保留", 1)
            chat.toggle_private()
            self.say(chat, "仅私密的合成词")
            chat.toggle_private()
            snap = store.archive.export()
            self.assertNotIn("咖啡".encode(), snap.read_bytes())
            self.say(chat, "面试改到下周一")
            self.say(chat, "面试是哪天")
            store.memory.mark("mock","面试",True)
            store.memory.mute("mock","面试",True)
            store.memory.set_auto("mock",False)
            store.memory.set_auto("mock",True)
            store.memory.forget("mock", "咖啡")
            store.begin("hold","deepseek","未完成请求","kurisu-v1","dual")
            self.assertGreater(store.archive.verify(), 0)
            self.assertNotIn("未完成请求".encode(), self.journal.read_bytes())
        with cli_store(self.path) as store:
            expected = digest(store.db)
            self.assertTrue(store.archive.active)
        self.lose_main()
        with self.assertRaises(Refused):
            Store(self.path)
        with cli_store(self.path, recover=True) as recovered:
            self.assertEqual(digest(recovered.db), expected)
            self.assertFalse(recovered.memory.recall("mock","面试"))
            now = recovered.memory.versions("mock","面试")[0].at
            self.assertFalse(review(recovered.memory, "mock", now).topics)
            recovered.memory.mute("mock","面试",False)
            self.assertEqual([t.key for t in review(recovered.memory, "mock", now).topics], ["面试"])
            self.assertTrue(recovered.memory.recall("mock","面试"))
            self.assertFalse(recovered.memory.versions("mock","咖啡"))
            self.assertEqual(recovered.memory.versions("ollama","咖啡")[0].value,"保留")
            self.assertNotIn("咖啡", str(recovered.recent("mock")))
            self.assertNotIn("仅私密", str(recovered.recent("mock")))
            self.assertFalse(recovered.timeline.indexed())
            self.assertFalse(recovered.timeline.find("mock","咖啡"))
            self.assertTrue(recovered.timeline.find("mock","面试"))
            event = recovered.memory.versions("mock","面试")[0]
            self.assertIn("改到", recovered.memory.source("mock",event.revision))
            self.assertEqual(recovered.pending()[0][0], "hold")
            recovered.reconcile("hold", 102)
            recovered.archive.verify()
        with self.assertRaises(Refused):
            Store(self.path, recover=True)

    def test_clear_and_recreate(self):
        with cli_store(self.path) as store:
            self.say(Chat(store,Mock(0)),"我喜欢咖啡")
            old = store.memory.versions("mock")[0].revision
            first = store.archive.export()
            store.clear("mock")
            store.archive.verify()
            store.archive.export()
            self.assertTrue(first.is_file())
        self.lose_main()
        with cli_store(self.path, recover=True) as recovered:
            self.assertFalse(recovered.memory.versions("mock"))
            self.assertFalse(recovered.recent("mock"))
            self.assertGreater(recovered.memory.put("mock","咖啡","新陈述",100),old)
            recovered.archive.verify()

    def test_history_links_after_rebuild(self):
        with cli_store(self.path) as store:
            chat = Chat(store,Mock(0))
            self.say(chat,"合成的纸船")
            store.archive.export()
            self.say(chat,"上一句说了什么？")
            self.assertTrue(store.timeline.find("mock","纸船"))
            store.archive.verify()
        self.lose_main()
        with cli_store(self.path, recover=True) as recovered:
            plan = recovered.timeline.preview("mock",1)
            self.assertEqual(len(plan.ids),2)
            recovered.timeline.erase("mock",plan)
            recovered.archive.verify()
            self.assertFalse(recovered.timeline.find("mock","纸船"))

    def test_fail_closed_on_missing_delta(self):
        with cli_store(self.path) as store:
            store.memory.put("mock","名字","合成用户",1)
            store.archive.export()
            store.memory.forget("mock","名字")
            store.memory.put("mock","地点","新地点",2)
            with store.db:
                store.db.execute("DELETE FROM vault.archive_delta WHERE position=1")
            with self.assertRaises(ArchiveError):
                store.archive.verify()
        self.lose_main()
        with self.assertRaises(Refused):
            Store(self.path, recover=True)
        db = sqlite3.connect(self.path)
        self.addCleanup(db.close)
        self.assertEqual(db.execute("SELECT count(*) FROM facts").fetchone()[0],0)

    def test_corrupt_snapshot_and_missing_sidecar(self):
        with cli_store(self.path) as store:
            saved = store.archive.export()
            saved.write_bytes(saved.read_bytes()[:-1])
            with self.assertRaises(ArchiveError):
                store.archive.verify()
        self.lose_main()
        with self.assertRaises(Refused):
            Store(self.path, recover=True)
        self.journal.rename(self.journal.with_suffix(".missing"))
        with self.assertRaises(Refused):
            Store(self.path, recover=True)

    def test_rolled_back_backup_directory(self):
        with cli_store(self.path) as store:
            self.say(Chat(store,Mock(0)), "我喜欢咖啡")
            store.archive.export()
        stale = self.journal.read_bytes()
        with cli_store(self.path) as store:
            store.memory.forget("mock","咖啡")
        self.lose_main()
        self.journal.write_bytes(stale)
        with self.assertRaisesRegex(Refused, "撤销"):
            Store(self.path, recover=True)

    def test_failed_export_and_atomic_change(self):
        with cli_store(self.path) as store:
            store.archive.export()
            old_head = store.archive.head()
            with patch("amadeus.archive.transform", side_effect=OSError):
                with self.assertRaises(OSError):
                    store.archive.export()
                with self.assertRaises(sqlite3.Error):
                    store.memory.put("mock","地点","不应提交",3)
            self.assertEqual(store.archive.head(), old_head)
            self.assertFalse(store.memory.versions("mock"))
            store.archive.verify()
            with self.assertRaises(RuntimeError), store.db:
                store.db.execute("INSERT INTO preferences VALUES('mock',0)")
                raise RuntimeError()
            self.assertTrue(store.memory.automatic("mock"))
            self.assertEqual(store.archive.head(),old_head)
