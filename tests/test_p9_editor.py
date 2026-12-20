"""Synthetic appointment editor authorization and replay."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from uuid import uuid4

from amadeus.p9_editor import editor_checkpoint, editor_pins, reschedule
from amadeus.p9_lab import RequestError
from amadeus.p9_ledger import DEVICES, SUBJECTS, LedgerError
from amadeus.p9_pilot_state import init_state, open_state


class AppointmentEditorTest(TestCase):
    def setUp(self):
        folder = self.enterContext(TemporaryDirectory())
        self.state = Path(folder) / "authority"
        init_state(self.state)
        self.ledger = self.enterContext(open_state(self.state))
        self.desktop, self.phone = DEVICES

    def event(self, seq=1, rev=1, day=7, phase="rescheduled", subject=SUBJECTS[0]):
        return dict(epoch=self.ledger.epoch, event_id=str(uuid4()), client_seq=seq,
                    subject=subject, expected_revision=rev, op="put",
                    payload=dict(day_offset=day, phase=phase))

    def seed(self, phase="planned"):
        self.ledger.submit(self.desktop, self.event(rev=0, day=2, phase=phase))

    def test_distinct_certificate_replaces_reader_only_in_editor(self):
        original = dict(zip(DEVICES, ("desk", "read")))
        for pin in original.values():
            with self.assertRaises(ValueError):
                editor_pins(original, pin)
        self.assertEqual(editor_pins(original, "edit"), {self.desktop:"desk", self.phone:"edit"})
        self.assertEqual(original[self.phone], "read")

    def test_cannot_create_revoke_change_phase_or_edit_project(self):
        revoke = self.event()
        revoke.pop("payload")
        revoke["op"] = "revoke"
        for command in (self.event(rev=0), self.event(subject=SUBJECTS[1]), revoke,
                        self.event(phase="done"), self.event(phase="planned")):
            with self.assertRaises(RequestError) as denied:
                reschedule(self.ledger, command)
            self.assertEqual(denied.exception.status, 403)
        self.assertEqual(self.ledger.checkpoint(self.phone, self.ledger.epoch)["client_seq"], 0)

    def test_no_op_or_completed_appointment_rejected(self):
        self.seed()
        with self.assertRaises(RequestError):
            reschedule(self.ledger, self.event(day=2))
        self.ledger.submit(self.desktop, self.event(seq=2, phase="done"))
        with self.assertRaises(RequestError):
            reschedule(self.ledger, self.event(rev=2, day=9))

    def test_lost_receipt_stale_sequence_and_concurrent_revision(self):
        self.seed()
        event = self.event()
        receipt = reschedule(self.ledger, event)
        self.assertEqual(reschedule(self.ledger, event), {**receipt, "replayed": True})
        for stale in (self.event(seq=2, rev=1), self.event(seq=1, rev=2, day=8),
                      {**event, "payload": self.event(day=8)["payload"]}):
            with self.assertRaises(LedgerError) as rejected:
                reschedule(self.ledger, stale)
            self.assertEqual(rejected.exception.status, 409)
        self.assertEqual(reschedule(self.ledger, self.event(2, 2, 8))["revision"], 3)

    def test_revocation_prevents_replay_and_new_write(self):
        self.seed()
        event = self.event()
        reschedule(self.ledger, event)
        revoke = self.event(seq=2, rev=2)
        revoke.pop("payload")
        revoke["op"] = "revoke"
        self.ledger.submit(self.desktop, revoke)
        for command in (event, self.event(2, 2, 9)):
            with self.assertRaises(LedgerError) as rejected:
                reschedule(self.ledger, command)
            self.assertEqual(rejected.exception.status, 410)
        rows = self.ledger.sync(self.phone, self.ledger.epoch, 0, 16)
        self.assertEqual(rows["kind"], "revocations")
        self.assertNotIn("payload", rows["records"][0])

    def test_historical_proof_is_mobile_only_bounded_and_retired(self):
        self.seed()
        request = {"epoch": self.ledger.epoch, "receipt_seq": 1}
        self.assertIsNone(editor_checkpoint(self.ledger, request)["receipt_id"])
        for bad in (True, None, 0, -1, 2001, "1"):
            with self.assertRaises(RequestError):
                editor_checkpoint(self.ledger, {**request, "receipt_seq": bad})
        with self.assertRaises(RequestError):
            editor_checkpoint(self.ledger, {**request, "device": self.desktop})
        with self.assertRaises(LedgerError):
            editor_checkpoint(self.ledger, {**request, "epoch": uuid4().hex})
        event = self.event()
        reschedule(self.ledger, event)
        reschedule(self.ledger, self.event(2, 2, 9))
        before = self.ledger.db.total_changes
        proof = editor_checkpoint(self.ledger, request)
        self.assertEqual(before, self.ledger.db.total_changes)
        self.assertEqual(proof["receipt_id"], event["event_id"])
        self.assertNotEqual(proof["last_event_id"], proof["receipt_id"])
        self.assertNotIn("payload", proof)
        revoke = self.event(2, 3)
        revoke.pop("payload")
        revoke["op"] = "revoke"
        self.ledger.submit(self.desktop, revoke)
        self.assertIsNone(editor_checkpoint(self.ledger, request)["receipt_id"])
