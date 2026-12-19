from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4
import sqlite3
import unittest
from unittest.mock import patch

from amadeus.p9_ledger import DB_NAME, DEVICES, Ledger, LedgerError


PC, PHONE = DEVICES
A, B = "sample-appointment","sample-project"


class FixtureLedgerTest(unittest.TestCase):
    def setUp(self):
        folder=TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path=Path(folder.name)/DB_NAME

    def command(self, ledger, n=1, subject=A, expected=0, *, phase="planned", day=2, revoke=False):
        row={"epoch":ledger.epoch,"event_id":str(uuid4()),"client_seq":n,"subject":subject,
             "expected_revision":expected,"op":"revoke" if revoke else "put"}
        if not revoke:
            row["payload"]={"day_offset":day,"phase":phase}
        return row

    def refuses(self, status, code, call, *args):
        with self.assertRaises(LedgerError) as caught:
            call(*args)
        self.assertEqual((caught.exception.status,caught.exception.code),(status,code))

    def test_same_id_scope_and_changed_payload_are_not_second_writes(self):
        with Ledger(self.path) as jar:
            create=self.command(jar)
            self.assertEqual(jar.submit(PC,create),{"seq":1,"revision":1,"replayed":False})
            reordered=dict(reversed(tuple(create.items())))
            self.assertEqual(jar.submit(PC,reordered),{"seq":1,"revision":1,"replayed":True})
            self.refuses(409,"event_payload_conflict",jar.submit,PC,
                         {**create,"payload":{"day_offset":5,"phase":"planned"}})
            self.refuses(409,"event_identity_conflict",jar.submit,PHONE,create)
            self.refuses(409,"client_sequence_conflict",jar.submit,PC,self.command(jar,1,expected=1))
            self.refuses(409,"revision_conflict",jar.submit,PHONE,self.command(jar))
            self.assertEqual(jar.submit(PHONE,self.command(jar,expected=1,day=4,phase="rescheduled")),
                             {"seq":2,"revision":2,"replayed":False})

    def test_revoke_before_ordinary_without_resurrection_or_cursor_holes(self):
        with Ledger(self.path) as jar:
            old=self.command(jar)
            jar.submit(PC,old)
            self.assertEqual(jar.sync(PHONE,jar.epoch,0,10)["next_after"],1)
            jar.submit(PC,self.command(jar,2,B))
            erase=self.command(jar,3,expected=1,revoke=True)
            jar.submit(PC,erase)
            self.assertEqual(jar.submit(PC,erase),{"seq":3,"revision":2,"replayed":True})
            self.refuses(410,"fixture_revoked",jar.submit,PC,old)
            self.refuses(410,"fixture_revoked",jar.submit,PHONE,self.command(jar,day=5))
            self.refuses(409,"ack_revocations_first",jar.submit,PHONE,self.command(jar,subject=B,expected=1))
            self.refuses(409,"ack_not_offered",jar.ack,PHONE,jar.epoch,3)
            self.assertEqual(jar.sync(PHONE,jar.epoch,1,10),
                             {"kind":"revocations","records":[{"seq":3,"subject":A,"revision":2}],
                              "next_after":1,"more":False})
            self.assertEqual(jar.ack(PHONE,jar.epoch,3),{"acknowledged":3})
            self.assertEqual(jar.ack(PHONE,jar.epoch,3),{"acknowledged":3})
            visible=jar.sync(PHONE,jar.epoch,1,10)
            self.assertEqual([item["subject"] for item in visible["records"]],[B])
            self.assertEqual(visible["next_after"],3)
            short=jar.sync(PHONE,jar.epoch,0,1)
            self.assertEqual(short,{"kind":"events","records":[],"next_after":1,"more":True})
            self.assertEqual(jar.sync(PHONE,jar.epoch,short["next_after"],10),visible)

    def test_revocation_batch_ack_cannot_skip_an_unoffered_marker(self):
        with Ledger(self.path) as jar:
            jar.submit(PC,self.command(jar))
            jar.submit(PC,self.command(jar,2,B))
            jar.submit(PC,self.command(jar,3,expected=1,revoke=True))
            jar.sync(PC,jar.epoch,0,1)
            jar.ack(PC,jar.epoch,3)
            jar.submit(PC,self.command(jar,4,B,1,revoke=True))
            first=jar.sync(PHONE,jar.epoch,0,1)
            self.assertTrue(first["more"])
            self.assertEqual(first["records"][0]["seq"],3)
            self.refuses(409,"ack_not_offered",jar.ack,PHONE,jar.epoch,4)
            jar.ack(PHONE,jar.epoch,3)
            second=jar.sync(PHONE,jar.epoch,0,1)
            self.assertEqual(second["records"][0]["seq"],4)
            jar.ack(PHONE,jar.epoch,4)
            self.assertEqual(jar.sync(PHONE,jar.epoch,0,10),
                             {"kind":"events","records":[],"next_after":4,"more":False})

    def test_only_known_fixture_schema_and_epoch_before_write(self):
        with Ledger(self.path) as jar:
            valid=self.command(jar)
            for bad in ({**valid,"private":True},{**valid,"text":"fictional"},
                        {**valid,"subject":"outside-fixtures"},{**valid,"client_seq":True},
                        {**valid,"payload":{"day_offset":True,"phase":"planned"}},
                        {**valid,"payload":{"day_offset":0,"phase":"arbitrary prose"}}):
                with self.assertRaises(LedgerError) as caught:
                    jar.submit(PC,bad)
                self.assertEqual(caught.exception.status,400)
            self.refuses(409,"epoch_mismatch",jar.submit,PC,{**valid,"epoch":"not-this-run"})
            self.refuses(400,"invalid_cursor",jar.sync,PHONE,jar.epoch,True,1)
            self.refuses(409,"cursor_ahead",jar.sync,PHONE,jar.epoch,1,1)
            self.assertEqual(jar.submit(PC,valid)["seq"],1)

    def test_database_reopen_retains_tombstone_and_device_watermark(self):
        with Ledger(self.path) as jar:
            epoch=jar.epoch
            jar.submit(PC,self.command(jar))
            jar.submit(PC,self.command(jar,2,expected=1,revoke=True))
            jar.sync(PHONE,epoch,0,10)
            jar.ack(PHONE,epoch,2)
        with Ledger(self.path) as jar:
            self.assertEqual(jar.epoch,epoch)
            self.assertEqual(jar.sync(PHONE,epoch,0,10),
                             {"kind":"events","records":[],"next_after":2,"more":False})
            self.refuses(410,"fixture_revoked",jar.submit,PHONE,self.command(jar))

    def test_refuses_non_fixture_file_and_keeps_it_unchanged(self):
        not_fixture=self.path.with_name("ordinary-fixture.sqlite3")
        self.refuses(503,"not_fixture_database",Ledger,not_fixture)
        self.assertFalse(not_fixture.exists())
        original=sqlite3.connect(self.path)
        with original:
            original.execute("CREATE TABLE unrelated(id INTEGER PRIMARY KEY)")
            original.execute("INSERT INTO unrelated VALUES(1)")
        original.close()
        saved=self.path.read_bytes()
        self.refuses(503,"not_fixture_database",Ledger,self.path)
        self.assertEqual(self.path.read_bytes(),saved)

    def test_capacity_limit_keeps_both_revocations_possible(self):
        with patch("amadeus.p9_ledger.MAX_EVENTS",4), Ledger(self.path) as jar:
            jar.submit(PC,self.command(jar))
            jar.submit(PC,self.command(jar,2,B))
            self.refuses(429,"fixture_limit",jar.submit,PHONE,self.command(jar,expected=1))
            self.assertEqual(len(jar.sync(PHONE,jar.epoch,0,10)["records"]),2)
            self.assertEqual(jar.submit(PC,self.command(jar,3,expected=1,revoke=True))["seq"],3)
            jar.sync(PC,jar.epoch,0,10)
            jar.ack(PC,jar.epoch,3)
            self.assertEqual(jar.submit(PC,self.command(jar,4,B,1,revoke=True))["seq"],4)
