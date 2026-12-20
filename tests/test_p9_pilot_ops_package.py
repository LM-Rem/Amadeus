from hashlib import sha256
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

from tools.build_p9_pilot_ops import FILENAME, PILOT_DIGEST, SOURCES, build


class PilotOpsPackageTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.source = self.root/"src"
        self.output = self.root/"out"
        self.output.mkdir()
        for name, path in SOURCES.items():
            target = self.source/path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(("synthetic "+name).encode())
        (self.source/"private.key").write_bytes(b"decoy no bundle")
        self.digest = sha256((self.source/SOURCES["Amadeus-P9-Pilot.pyz"]).read_bytes()).hexdigest()

    def test_exact_stable_payload_manifest_and_no_overwrite(self):
        first = build(self.source, self.output, expected_digest=self.digest)
        second_output = self.root/"second"
        second_output.mkdir()
        for source in SOURCES.values():
            os.utime(self.source/source, (123456789, 123456789))
        second = build(self.source, second_output, expected_digest=self.digest)
        self.assertEqual(first.read_bytes(), second.read_bytes())
        with ZipFile(first) as archive:
            self.assertEqual(archive.namelist(), sorted((*SOURCES, "manifest.json")))
            manifest = json.loads(archive.read("manifest.json"))
            self.assertEqual(manifest, {"schema": 1, "kind": "p9-pilot-ops-linux",
                                        "files": {name: sha256(archive.read(name)).hexdigest() for name in SOURCES}})
            for name, source in SOURCES.items():
                self.assertEqual(archive.read(name), (self.source/source).read_bytes())
        with self.assertRaises(FileExistsError):
            build(self.source, self.output, expected_digest=self.digest)

    def test_fixed_cli_pin_and_mismatch_do_not_publish(self):
        self.assertEqual(PILOT_DIGEST, "ab4652671f3d4d738961b7753cfcc80b1c855ae07d9d293b110658ae8e91008a")
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            build(self.source, self.output)
        self.assertFalse((self.output/FILENAME).exists())

    def test_reject_linked_source_and_output(self):
        target = self.source/SOURCES["README.md"]
        shifted = target.with_suffix(".fixture")
        target.rename(shifted)
        try:
            target.symlink_to(shifted)
            alias = self.root/"linked-output"
            alias.symlink_to(self.output, target_is_directory=True)
        except OSError:
            self.skipTest("Symlink creation unavailable")
        with self.assertRaisesRegex(ValueError, "linked"):
            build(self.source, self.output, expected_digest=self.digest)
        with self.assertRaisesRegex(ValueError, "linked"):
            build(self.source, alias, expected_digest=self.digest)
        self.assertEqual(list(self.output.iterdir()), [])
