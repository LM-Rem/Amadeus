import json
from pathlib import Path
from tempfile import TemporaryDirectory
import os
import unittest

from amadeus.core import Store, cli_store
from amadeus import management, pocket_import as pocket

T0 = 1797648000000


def file(*rows):
    return json.dumps({"format":pocket.FORMAT,"turns":[
        {"at":t,"question":q,"answer":a} for t,q,a in rows]}).encode()


class PocketTests(unittest.TestCase):
    def test_format_and_bounds(self):
        for bad in (b"[]",b'{ "format": "bad", "turns": [] }',
                    b'{"format":"bad","format":"amadeus-pocket-history-v1","turns":[]}',
                    file((True,"q","a")),file((T0,"q","")),file((T0,"q","\ud800")),
                    file(*[(T0,"q","a")]*31), b" "*(pocket.LIMIT+1)):
            with self.assertRaises(ValueError):
                pocket.parse(bad)

    def test_conflicts_within_file_skip_both_and_duplicate_count(self):
        with TemporaryDirectory() as tmp:
            db=Store(Path(tmp)/"p.db")
            try:
                rows=pocket.parse(file((T0,"X","A"),(T0,"X","B"),(T0+1,"Y","A"),(T0+1,"Y","A")))
                preview=pocket.prepare(db,rows)
                self.assertEqual(tuple(e.state for e in preview.entries),("conflict","conflict","new","duplicate"))
                self.assertFalse(db.recent("pocket"))
                with self.assertRaisesRegex(ValueError,"同机"):
                    pocket.apply(db,preview)
                with self.assertRaisesRegex(ValueError,"私密"):
                    pocket.prepare(db,rows,private=True)
                with self.assertRaisesRegex(ValueError,"私密"):
                    pocket.apply(db,preview,private=True)
            finally:
                db.db.close()

    @unittest.skipUnless(os.name=="nt","Windows current-user DPAPI")
    def test_actual_backup_import_conflict_delete_replay_and_restore(self):
        turns=pocket.parse(file((T0,"合成交接","手机版原文"),(T0+8000,"折纸模型","分四步做")))
        with TemporaryDirectory() as tmp:
            path=Path(tmp)/"db.sqlite"
            with cli_store(path) as db:
                db.archive.export()
                plan=pocket.prepare(db,turns)
                self.assertEqual(pocket.apply(db,plan),2)
                self.assertFalse(db.recent("mock"))
                self.assertFalse(db.memory.context("mock") if hasattr(db.memory,"context") else db.memory.versions("mock"))
                self.assertEqual(len(management.page(db,"mock","kurisu-v3","pocket").rows),2)
                self.assertEqual(db.timeline.find("pocket","折纸")[0].stamp,T0//1000+8)
                with self.assertRaisesRegex(ValueError,"已有变化"):
                    pocket.apply(db,plan)
                self.assertEqual(pocket.prepare(db,turns).additions,0)
                conflict=pocket.parse(file((T0,"合成交接","未采纳的一版")))
                self.assertEqual(pocket.prepare(db,conflict).entries[0].state,"conflict")
                erase=db.timeline.preview("pocket",1)
                pocket.erase(db,erase)
                self.assertEqual(pocket.prepare(db,turns).entries[0].state,"removed")
                self.assertFalse(db.timeline.find("pocket","合成交接"))
                db.timeline.build()
                self.assertFalse(db.timeline.find("pocket","合成交接"))
                self.assertGreater(db.archive.verify(),0)
            path.rename(path.with_suffix(".retained"))
            with cli_store(path,recover=True) as restored:
                states=[entry.state for entry in pocket.prepare(restored,turns).entries]
                self.assertEqual(states,["removed","duplicate"])
                self.assertFalse(restored.timeline.find("pocket","合成交接"))
                self.assertEqual(len(restored.timeline.find("pocket","折纸")),1)

