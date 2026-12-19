from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from amadeus.p9_lab import running_lab
from amadeus.p9_ledger import DEVICES, SUBJECTS
from amadeus.p9_replica import Replica

A, B = SUBJECTS


class ReplicaTest(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.now = 0
        service = running_lab(clock=lambda: self.now)
        self.lab = service.__enter__()
        self.addCleanup(service.__exit__, None, None, None)
        self.pc = self.open(0)
        self.pc.sync()
        self.pc.queue(A, 1)
        self.pc.sync()
        self.phone = self.open(1)
        self.phone.sync()

    def open(self, index, root=None):
        client = Replica(root or self.root, self.lab, DEVICES[index])
        self.addCleanup(client.close)
        return client

    def test_offline_restart_and_original(self):
        self.phone.queue(A, 4)
        self.phone.close()
        phone = self.open(1)
        with self.assertRaises(RuntimeError):
            phone.view(A)
        phone.sync()
        self.pc.sync()
        self.assertEqual(self.pc.view(A), phone.view(A))
        self.assertEqual(phone.view(A)["current"], dict(subject=A, revision=2, original=1, day=4))
        self.assertIsNone(phone.view(A)["draft"])

    def test_conflict_does_not_block_independent_write(self):
        self.phone.queue(A, 3)
        self.phone.queue(B, 5)
        self.pc.queue(A, 2)
        self.pc.sync()
        self.phone.sync()
        self.assertTrue(self.phone.view(A)["draft"]["conflict"])
        self.assertEqual(self.phone.view(A)["current"]["day"], 2)
        self.assertEqual(self.phone.view(B)["current"]["day"], 5)
        self.phone.discard(A)
        self.phone.queue(A, 6)
        self.phone.sync()
        self.assertEqual(self.phone.view(A)["current"]["revision"], 3)

    def lose_reply(self, path):
        request = self.phone.http.request
        def interrupt(method, route, body=None):
            result = request(method, route, body)
            if route == path:
                self.assertIn(result[0], (200, 201))
                raise ConnectionError()
            return result
        with patch.object(self.phone.http, "request", interrupt), self.assertRaises(ConnectionError):
            self.phone.sync()

    def test_lost_receipt_then_restart(self):
        self.phone.queue(A, 4)
        self.phone.queue(B, 3)
        self.lose_reply("/events")
        self.phone.close()
        phone = self.open(1)
        phone.sync()
        self.assertIsNone(phone.view(A)["draft"])
        self.assertEqual(phone.view(A)["current"]["revision"], 2)
        self.assertEqual(phone.view(B)["current"]["revision"], 1)

    def test_withdrawal_between_pull_and_submit(self):
        self.phone.queue(A, 3)
        self.phone.queue(B, 4)
        request = self.phone.http.request

        def withdraw(method, route, body=None):
            if route == "/events" and body["subject"] == A:
                self.pc.queue(A, None)
                self.pc.sync()
            return request(method, route, body)

        with patch.object(self.phone.http, "request", withdraw):
            self.phone.sync()
        self.assertEqual(self.phone.view(A), dict(current=None, draft=None, retired=True))
        self.assertEqual(self.phone.view(B)["current"]["day"], 4)

    def test_restart_rejects_other_epoch(self):
        self.phone.close()
        with running_lab() as other, self.assertRaises(ValueError):
            Replica(self.root, other, DEVICES[1])

    def test_restored_snapshot_after_ack_lost(self):
        self.phone.queue(A, 6)
        old = self.root / "old"
        old.mkdir()
        snapshot = self.open(1, old)
        self.phone.db.backup(snapshot.db)
        snapshot.close()
        self.pc.queue(A, None)
        self.pc.sync()
        self.lose_reply("/sync/ack")
        for table in ("draft", "cache"):
            self.assertFalse(self.phone.db.execute("SELECT * FROM " + table).fetchall())
        self.phone.close()
        restored = self.open(1, old)
        restored.sync()
        self.assertEqual(restored.view(A), dict(current=None, draft=None, retired=True))
        with self.assertRaises(ValueError):
            restored.queue(A, 2)

    def test_device_revocation_and_expiry(self):
        self.phone.queue(A, 2)
        self.lab.revoke(DEVICES[1])
        with self.assertRaises(PermissionError):
            self.phone.sync()
        with self.assertRaises(RuntimeError):
            self.phone.view(A)
        self.assertFalse(self.phone.db.execute("SELECT * FROM draft").fetchall())
        self.pc.sync()
        self.now = 3600
        with self.assertRaises(PermissionError):
            self.pc.sync()

    def test_reject_non_fixture_data(self):
        for subject, day in [(A, True), (A, 32), (A, "private"), ("other", 0)]:
            with self.assertRaises(ValueError):
                self.phone.queue(subject, day)
        self.phone.http.token = self.lab.tokens[DEVICES[0]]
        with self.assertRaisesRegex(RuntimeError, "wrong device"):
            self.phone.sync()
