"""Offline field acceptance never upgrades manual receipts to a launch pass."""
from contextlib import redirect_stdout
from hashlib import sha256
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from tools import field_acceptance as field


class FieldAcceptanceTest(TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.files = {}
        for role, (location, _) in field.FILES.items():
            raw = b"synthetic " + role.encode()
            self.files[role] = location, sha256(raw).hexdigest()
            path = self.root/"build"/location
            path.parent.mkdir(parents=True,exist_ok=True)
            path.write_bytes(raw)
        patcher = patch.object(field, "FILES", self.files)
        patcher.start()
        self.addCleanup(patcher.stop)

    def cli(self, *args):
        with redirect_stdout(StringIO()) as out:
            status = field.main(args,base=self.root)
        return status,json.loads(out.getvalue())

    def test_read_only_default_and_closed_receipt(self):
        code, status = self.cli()
        self.assertEqual(code,0)
        self.assertTrue(status["phone_candidate_matches_prior_local_evidence"])
        self.assertFalse(status["physical_device_automatically_verified"])
        self.assertFalse(status["production_ready"])
        self.assertFalse((self.root/"build/field-acceptance").exists())
        code, output = self.cli("new", "phone")
        self.assertEqual(code,0)
        ident = output["manual_receipt"]["id"]
        self.assertFalse(output["manual_receipt"]["checklist_all_reported_pass"])
        for step in field.TRACKS["phone"]:
            code, output = self.cli("record",ident,step,"passed")
            self.assertEqual(code,0)
        self.assertTrue(output["manual_receipt"]["checklist_all_reported_pass"])
        self.assertEqual(output["manual_receipt"]["evidence_level"],"self_reported_not_independently_verified")
        self.assertFalse(output["production_ready"])
        self.assertFalse(output["physical_device_automatically_verified"])

    def test_conflict_steps_are_independent_from_phone_and_from_each_other(self):
        code, output = self.cli("new", "conflict")
        self.assertEqual(code, 0)
        card = output["manual_receipt"]
        ident = card["id"]
        self.assertEqual(set(card["steps"]), {"same-date-delete", "same-date-keep",
                                              "review-divergence", "rebase-draft", "reconnect-once"})
        self.assertEqual(self.cli("record", ident, "draft-reason", "passed")[0], 3)
        for step in card["steps"]:
            outcome = "blocked" if step == "same-date-delete" else "passed"
            self.assertEqual(self.cli("record", ident, step, outcome)[0], 0)
        _, saved = self.cli("show", ident)
        self.assertFalse(saved["manual_receipt"]["checklist_all_reported_pass"])
        self.assertEqual(saved["manual_receipt"]["steps"]["same-date-delete"]["outcome"], "blocked")
        _, phone = self.cli("new", "phone")
        self.assertEqual(self.cli("record", phone["manual_receipt"]["id"],
                                  "same-date-keep", "passed")[0], 3)

    def test_old_version_or_mixed_hash_card_is_not_read_or_changed(self):
        _, output = self.cli("new", "phone")
        ident = output["manual_receipt"]["id"]
        path = field.receipt_path(self.root, ident)
        for role in (None, *self.files):
            with self.subTest(role=role):
                data = field.new_receipt("phone", ident)
                if role is None:
                    data["candidate"] = "0.1.0-preview.105"
                else:
                    data["artifact_identity"][role] = "0"*64
                raw = json.dumps(data).encode()
                path.write_bytes(raw)
                self.assertEqual(self.cli("show", ident)[0], 3)
                self.assertEqual(self.cli("record", ident, "offline-launch", "passed")[0], 3)
                self.assertEqual(path.read_bytes(), raw)

    def test_stale_artifact_cannot_open_or_edit(self):
        code, output = self.cli("new", "cloud")
        self.assertEqual(code,0)
        ident = output["manual_receipt"]["id"]
        same_name = self.root/"build"/field.FILES["pocket-arm64"][0]
        same_name.write_bytes(b"not the verified candidate")
        code, output = self.cli("show",ident)
        self.assertEqual(code,3)
        self.assertEqual(output["inventory"]["pocket-arm64"],"digest-mismatch")
        self.assertFalse(output["manual_receipt"]["checklist_all_reported_pass"])
        self.assertFalse(output["cloud_trial_automatically_enabled"])
        self.assertEqual(self.cli("new","phone")[0],3)
        self.assertEqual(self.cli("record",ident,"tls-auth","passed")[0],3)

    def test_unexpected_data_is_not_imported_or_echoed(self):
        code, output = self.cli("new","phone")
        ident = output["manual_receipt"]["id"]
        path = field.receipt_path(self.root,ident)
        unsafe = field.load_receipt(path,ident)
        unsafe["notes"] = "SYNTHETIC-SECRET-THAT-MUST-NOT-ECHO"
        raw = json.dumps(unsafe).encode()
        path.write_bytes(raw)
        code, output = self.cli("show",ident)
        self.assertEqual(code,3)
        self.assertNotIn("SYNTHETIC-SECRET",str(output))
        self.assertEqual(self.cli("record",ident,"offline-launch","failed")[0],3)
        self.assertEqual(path.read_bytes(),raw)
        self.assertEqual(self.cli("show","../abc")[0],3)

    def test_outdated_receipt_cannot_be_used_by_a_new_candidate(self):
        code, output = self.cli("new", "phone")
        self.assertEqual(code, 0)
        ident = output["manual_receipt"]["id"]
        path = field.receipt_path(self.root, ident)
        original = path.read_bytes()
        with patch.object(field, "CANDIDATE", "0.1.0-preview.9999"):
            self.assertEqual(self.cli("show", ident)[0], 3)
            self.assertEqual(self.cli("record", ident, "offline-launch", "passed")[0], 3)
        self.assertEqual(path.read_bytes(), original)
