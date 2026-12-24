from contextlib import closing
from pathlib import Path
from shutil import copyfile
from tempfile import TemporaryDirectory
from unittest import TestCase
from uuid import uuid4
import sqlite3
from amadeus.web_memory_component_store import ComponentStore
from amadeus.web_component_external_witness import ComponentExternalWitness


class Independent(TestCase):
    def setUp(self):
        self.root=Path(self.enterContext(TemporaryDirectory())).resolve()
        self.pair=str(uuid4())
        self.a=ComponentStore.initialize(self.root/"cloud.db",self.root/"cloud.floor",pair=self.pair,node="cloud")
        self.b=ComponentStore.initialize(self.root/"pc.db",self.root/"pc.floor",pair=self.pair,node="pc")
        self.addCleanup(lambda:(self.a.close(),self.b.close()))
        w=self.root/"independent";w.mkdir()
        self.w=ComponentExternalWitness.initialize(w/"checkpoint.db",(self.a,self.b))
    def turn(self):
        return self.a.append_turn(str(uuid4()),"原始合成证据","はい。｜回答。",context=self.a.freeze((),mode="normal"),mode="normal")
    def test_restore_both_local_files_refused_by_independent_witness(self):
        u,a=self.turn()
        self.b.ingest(self.a.export(0,mode="normal"),authenticated_peer="cloud",mode="normal")
        bak=self.root/"prior";bak.mkdir()
        self.a.close()
        copyfile(self.root/"cloud.db",bak/"old.db");copyfile(self.root/"cloud.floor",bak/"old.floor")
        self.a=ComponentStore(self.root/"cloud.db",self.root/"cloud.floor",pair=self.pair,node="cloud")
        self.a.withdraw(str(uuid4()),"turn",u.operation,mode="normal")
        self.b.ingest(self.a.export(self.b.stats(mode="normal")["received"],mode="normal"),authenticated_peer="cloud",mode="normal")
        self.w.assess(self.a,advance=True);self.w.assess(self.b,advance=True)
        self.a.close()
        copyfile(bak/"old.db",self.root/"cloud.db");copyfile(bak/"old.floor",self.root/"cloud.floor")
        self.a=ComponentStore(self.root/"cloud.db",self.root/"cloud.floor",pair=self.pair,node="cloud")
        # A local pair of mutually stale files can open; the independent gate refuses it.
        with self.assertRaisesRegex(ValueError,"external_witness_rollback"):
            self.w.assess(self.a)
        self.assertEqual(self.b.status(a,mode="normal"),"invalid")
    def test_missing_revocation_refused_at_higher_revision_even_if_metadata_changed(self):
        u,_=self.turn();self.a.withdraw(str(uuid4()),"turn",u.operation,mode="normal")
        prior=self.w.assess(self.a,advance=True)
        self.assertGreater(prior["withdrawals"],0)
        # Simulate corruption in an owned synthetic projection without modifying the witness.
        with closing(sqlite3.connect(self.a.path)) as db,db:
            db.execute("DELETE FROM dead")
        self.turn() # higher revision but missing previously witnessed tombstone
        with self.assertRaisesRegex(ValueError,"revocation_missing"):
            self.w.assess(self.a)
    def test_pair_binding_and_no_implicit_reinitialization(self):
        with self.assertRaises(ValueError):
            ComponentExternalWitness.initialize(self.root/"not-independent.db",(self.a,self.b))
        with self.assertRaises(FileExistsError):
            ComponentExternalWitness.initialize(self.w.path,(self.a,self.b))
        with self.assertRaises(ValueError):
            ComponentExternalWitness(self.w.path,str(uuid4()))
    def test_witness_read_check_does_not_advance(self):
        before=self.w.path.read_bytes()
        self.turn();r=self.w.assess(self.a)
        self.assertFalse(r["recorded"]);self.assertEqual(self.w.path.read_bytes(),before)
        self.assertTrue(self.w.assess(self.a,advance=True)["recorded"])

    def test_pending_intent_refuses_reads_until_same_withdrawal_finishes(self):
        u,a=self.turn()
        op=str(uuid4())
        self.w.reserve_withdrawal(self.a,op,"turn",u.operation)
        with self.assertRaisesRegex(ValueError,"external_withdrawal_pending"):
            self.w.assess(self.a)
        with self.assertRaisesRegex(ValueError,"external_withdrawal_pending"):
            self.w.reserve_withdrawal(self.a,str(uuid4()),"turn",u.operation)
        reopened=ComponentExternalWitness(self.w.path,self.pair)
        with self.assertRaisesRegex(ValueError,"external_withdrawal_pending"):
            reopened.assess(self.a)
        self.assertTrue(reopened.withdraw(self.a,op,"turn",u.operation)["recorded"])
        self.assertTrue(reopened.assess(self.a)["ok"])
        self.assertEqual(self.a.status(a,mode="normal"),"invalid")