
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from contextlib import closing
from unittest.mock import patch
import sqlite3
import unittest

from amadeus.core import Store, cli_store
from amadeus.desktop import recover_missing
from amadeus.recovery import recovery_state


class RecoveryRetryTest(unittest.TestCase):
    def test_exact_pre_label_schema_can_retry_but_partial_schema_cannot(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp)/"old.sqlite"
            Path(str(path)+".recovery.sqlite3").touch()
            with closing(Store(":memory:").db) as source, closing(sqlite3.connect(path)) as db:
                source.backup(db)
                db.execute("DROP TABLE pocket_cache")
                self.assertEqual(recovery_state(path),"empty")
                db.execute("DROP TRIGGER label_update")
                self.assertEqual(recovery_state(path),"unrecognized")
                db.executescript("""
                    DROP TRIGGER label_insert;
                    DROP TRIGGER label_delete;
                    DROP TABLE note_labels;
                    DROP INDEX by_control_candidates;
                    DROP INDEX by_provider_card;
                """)
                self.assertEqual(recovery_state(path),"empty")
                db.execute("CREATE TABLE extra(id INTEGER)")
                self.assertEqual(recovery_state(path),"unrecognized")

    @unittest.skipUnless(os.name == "nt", "Windows DPAPI")
    def test_real_failure_then_retry_keeps_snapshot_and_replays_deletion(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "synthetic.sqlite3"
            with cli_store(path) as store:
                store.db.execute("INSERT INTO turns(id,provider,question,answer,status) VALUES"
                                 "('old','mock','待删除合成内容','','done')")
                store.db.commit()
                with store.db:
                    store.db.executemany("INSERT INTO pocket_cache VALUES(?,?,'held',1)",
                                         [("a"*64,"mock"),("b"*64,"ollama")])
                snapshot = store.archive.export()
                store.clear("mock")
                with store.db:
                    store.db.execute("INSERT INTO turns(id,provider,question,answer,status) VALUES"
                                     "('new','mock','应保留合成内容','','done')")
                delta = store.archive.root / "changes.sqlite3"
                witness = store.archive.witness
            path.rename(path.with_suffix(".retained"))
            held = delta.with_suffix(".held")
            delta.rename(held)
            with patch("tkinter.simpledialog.askstring",return_value="RESTORE"), \
                    patch("tkinter.messagebox.showerror") as error:
                self.assertFalse(recover_missing(None,path))
                self.assertTrue(error.called)
            self.assertEqual(recovery_state(path),"empty")
            held.rename(delta)
            originals = [p.read_bytes() for p in (path,snapshot,delta,witness)]
            with patch("tkinter.simpledialog.askstring",return_value=None):
                self.assertFalse(recover_missing(None,path))
            self.assertEqual(originals,[p.read_bytes() for p in (path,snapshot,delta,witness)])
            with patch("tkinter.simpledialog.askstring",return_value="RESTORE"):
                self.assertTrue(recover_missing(None,path))
            with cli_store(path) as store:
                self.assertEqual(store.db.execute("SELECT id FROM turns").fetchall(),[("new",)])
                self.assertEqual(store.db.execute("SELECT scope,state,checked FROM pocket_cache ORDER BY scope").fetchall(),
                                 [("mock","pending",0),("ollama","held",1)])
                store.archive.verify()

    def test_unrelated_object_populated_and_corrupt_not_opened_for_write(self):
        with TemporaryDirectory() as tmp:
            for case in ("unknown","populated","corrupt"):
                with self.subTest(case=case):
                    path = Path(tmp)/f"{case}.sqlite3"
                    with closing(Store(path).db) as db:
                        with db:
                            if case == "unknown":
                                db.execute("CREATE TABLE custom(name TEXT)")
                            elif case == "populated":
                                db.execute("INSERT INTO turns(id,provider,question) VALUES('fixture','mock','保留')")
                    if case == "corrupt":
                        path.write_bytes(b"synthetic corrupt database")
                    witness=Path(str(path)+".recovery.sqlite3")
                    witness.write_bytes(b"synthetic witness")
                    before=(path.read_bytes(),witness.read_bytes())
                    with patch("tkinter.simpledialog.askstring") as asked, \
                            patch("tkinter.messagebox.showerror") as error:
                        self.assertFalse(recover_missing(None,path))
                        asked.assert_not_called()
                        error.assert_called_once()
                    self.assertEqual(before,(path.read_bytes(),witness.read_bytes()))

    def test_unreadable_increment_returns_visible_error_without_overwriting(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp)/"broken-backup.sqlite3"
            with closing(Store(path).db):
                pass
            witness=Path(str(path)+".recovery.sqlite3")
            witness.touch()
            vault=Path(str(path)+".backups")
            vault.mkdir()
            delta=vault/"changes.sqlite3"
            delta.write_bytes(b"synthetic invalid SQLite file")
            before=tuple(p.read_bytes() for p in (path,witness,delta))
            with patch("tkinter.simpledialog.askstring",return_value="RESTORE"), \
                    patch("tkinter.messagebox.showerror") as error:
                self.assertFalse(recover_missing(None,path))
                self.assertIn("重开管理入口",error.call_args.args[1])
            self.assertEqual(before,tuple(p.read_bytes() for p in (path,witness,delta)))

    def test_confirmation_does_not_override_locked_recheck(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp)/"race.sqlite3"
            with closing(Store(path).db):
                pass
            witness=Path(str(path)+".recovery.sqlite3")
            witness.touch()
            self.assertEqual(recovery_state(path),"empty")
            changed = []
            def become_nonempty(*args,**kwargs):
                with closing(sqlite3.connect(path)) as db, db:
                    db.execute("CREATE TABLE custom(name TEXT)")
                    db.execute("INSERT INTO custom VALUES('must survive')")
                changed.append(path.read_bytes())
                return "RESTORE"
            with patch("tkinter.simpledialog.askstring",side_effect=become_nonempty), \
                    patch("tkinter.messagebox.showerror") as error:
                self.assertFalse(recover_missing(None,path))
                self.assertIn("未打开写入",error.call_args.args[1])
            self.assertEqual(path.read_bytes(),changed[0])

