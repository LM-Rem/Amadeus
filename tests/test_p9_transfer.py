from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from threading import Barrier
import unittest
from unittest.mock import patch

from amadeus.p9_failover import exercise
from amadeus.p9_lab import running_lab
from amadeus.p9_ledger import DEVICES, SUBJECTS, Ledger, LedgerError
from amadeus.p9_transfer import PrimaryPair
from amadeus.p9_transport import Transport

PC, PHONE = DEVICES
A = SUBJECTS[0]


class TransferTest(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.pair = PrimaryPair(self.root)
        self.pc = self.pair.open("pc")
        self.addCleanup(self.pc.db.close)
        self.epoch = self.pc.epoch
        self.wire = Transport(0, self.epoch, "")
        self.create = self.wire.event(1, A, 0, day=1, phase="planned")

    def test_old_handles_and_other_nodes_are_fenced(self):
        with self.assertRaisesRegex(LedgerError, "authority_required"):
            Ledger(self.pair.path("pc"))
        with self.assertRaisesRegex(LedgerError, "freeze_required"):
            self.pair.promote("cloud", self.epoch)
        with self.pair.open("cloud") as standby:
            with self.assertRaisesRegex(LedgerError, "primary_unavailable"):
                standby.checkpoint(PC, standby.epoch)
            self.pc.submit(PC, self.create)
            self.pair.freeze("pc", self.epoch)
            with self.assertRaises(LedgerError):
                self.pc.sync(PC, self.epoch, 0, 1)
            epoch = self.pair.promote("cloud", self.epoch)
            with self.assertRaisesRegex(LedgerError, "primary_unavailable"):
                standby.checkpoint(PC, standby.epoch)
        with self.pair.open("cloud") as cloud:
            self.assertTrue(cloud.submit(PC, {**self.create, "epoch": epoch})["replayed"])
            with self.assertRaisesRegex(LedgerError, "epoch_mismatch"):
                cloud.submit(PC, self.create)
        with self.assertRaises(LedgerError):
            self.pair.freeze("cloud", self.epoch)

    def test_missing_revocation_blocks_recovery(self):
        self.pc.submit(PC, self.create)
        self.pc.submit(PC, self.wire.event(2, A, 1))
        self.pair.freeze("pc", self.epoch)
        with closing(sqlite3.connect(self.pair.journal)) as db, db:
            db.execute("DELETE FROM withdrawals")
        with self.assertRaisesRegex(LedgerError, "recovery_mismatch"):
            self.pair.promote("cloud", self.epoch)
        for node in ("pc", "cloud"):
            with self.pair.open(node) as service, self.assertRaises(LedgerError):
                service.checkpoint(PHONE, service.epoch)

    def test_incomplete_journal_fails_closed(self):
        self.pc.submit(PC, self.create)
        with closing(sqlite3.connect(self.pair.journal)) as db, db:
            db.execute("DELETE FROM log")
        with self.assertRaises(LedgerError):
            self.pc.sync(PC, self.epoch, 0, 64)
        self.pair.freeze("pc", self.epoch)
        with self.assertRaises(LedgerError):
            self.pair.promote("cloud", self.epoch)

    def test_failure_between_record_and_commit_rolls_back_both_files(self):
        record = self.pair.record
        def fail(db):
            record(db)
            raise sqlite3.OperationalError("simulated write failure")
        with patch.object(self.pair, "record", fail), self.assertRaises(sqlite3.OperationalError):
            self.pc.submit(PC, self.create)
        self.assertEqual(self.pc.checkpoint(PC, self.epoch)["client_seq"], 0)
        self.assertFalse(self.pc.submit(PC, self.create)["replayed"])

    def test_interrupted_promotion_reopen_and_resume(self):
        self.pc.submit(PC, self.create)
        self.pc.submit(PC, self.wire.event(2, A, 1))
        self.pc.sync(PHONE, self.epoch, 0, 1)
        self.pair.freeze("pc", self.epoch)
        with patch.object(self.pair, "_compare", side_effect=OSError()), self.assertRaises(OSError):
            self.pair.promote("cloud", self.epoch)
        with self.assertRaises(LedgerError):
            PrimaryPair.reopen(self.root, "wrong")
        pair = PrimaryPair.reopen(self.root, self.pair.cluster_id)
        epoch = pair.promote("cloud", self.epoch)
        with pair.open("cloud") as cloud:
            self.assertEqual(cloud.ack(PHONE, epoch, 2)["acknowledged"], 2)
            self.assertFalse(cloud.sync(PHONE, epoch, 0, 64)["records"])
            self.assertEqual(cloud.checkpoint(PHONE, epoch)["retired"], [A])

    def test_freeze_racing_with_commit_has_one_outcome(self):
        barrier = Barrier(2)
        def write():
            with self.pair.open("pc") as other:
                barrier.wait(timeout=5)
                try:
                    return other.submit(PC, self.create)["seq"]
                except LedgerError as exc:
                    self.assertEqual(exc.code, "primary_unavailable")
                    return 0
        with ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(write)
            barrier.wait(timeout=5)
            tip = self.pair.freeze("pc", self.epoch)
            self.assertEqual(tip, future.result(timeout=5))
        epoch = self.pair.promote("cloud", self.epoch)
        with self.pair.open("cloud") as cloud:
            self.assertEqual(cloud.checkpoint(PC, epoch)["client_seq"], tip)
            self.assertEqual(len(cloud.sync(PC, epoch, 0, 2)["records"]), tip)

    def test_disabled_device_cannot_return_on_new_node(self):
        with running_lab(pair=self.pair, node="pc") as lab:
            lab.revoke(PHONE)
        self.pair.freeze("pc", self.epoch)
        epoch = self.pair.promote("cloud", self.epoch)
        with running_lab(pair=self.pair, node="cloud") as lab:
            phone = Transport(lab.port, epoch, lab.tokens[PHONE])
            self.assertEqual(phone.request("POST", "/checkpoint", {"epoch": epoch})[0], 401)
            pc = Transport(lab.port, epoch, lab.tokens[PC])
            self.assertEqual(pc.request("POST", "/checkpoint", {"epoch": epoch})[0], 200)


class TransferLoopbackTest(unittest.TestCase):
    def test_round_trip(self):
        self.assertEqual(exercise()["accepted_events"], 5)

    def test_expired_requests_return_complete_response(self):
        now = 0
        with running_lab(clock=lambda: now) as lab:
            client = Transport(lab.port, lab.epoch, lab.tokens[PHONE])
            now = 3600
            for _ in range(25):
                self.assertEqual(client.request("POST", "/checkpoint", {"epoch": lab.epoch}),
                                 (401, {"error": "credential_required"}))
