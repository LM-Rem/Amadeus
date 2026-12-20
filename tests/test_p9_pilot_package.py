import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

from tools.build_p9_pilot import ALLOWLIST, FILENAME, build


class PilotPackageTest(unittest.TestCase):
    def fixture(self, root):
        src = root/"src"
        (src/"amadeus").mkdir(parents=True)
        for name in ALLOWLIST:
            (src/name).write_text("# harmless synthetic file\n", encoding="utf8")
        (src/"amadeus/p9_pilot.py").write_text(
            "import sys\ndef main():\n    print(sys.argv[1])\n    return 0\n", encoding="utf8")
        for name in ("amadeus/private.key", "amadeus/secret.sqlite3", "amadeus/extra.py", ".env"):
            (src/name).write_bytes(b"DO NOT BUNDLE THIS")
        return src

    def test_deterministic_allowlist_executable_no_overwrite(self):
        with TemporaryDirectory() as td:
            root = Path(td)
            src = self.fixture(root)
            one, two = root/"one", root/"two"
            one.mkdir()
            two.mkdir()
            a = build(src, one)
            for name in ALLOWLIST:
                os.utime(src/name, (123456789, 123456789))
            b = build(src, two)
            original = a.read_bytes()
            self.assertEqual(original, b.read_bytes())
            self.assertTrue(original.startswith(b"#!/usr/bin/env python3\n"))
            with ZipFile(a) as archive:
                self.assertEqual(archive.namelist(), sorted((*ALLOWLIST, "__main__.py")))
                self.assertIsNone(archive.testzip())
                self.assertNotIn(b"DO NOT BUNDLE THIS", b"".join(archive.read(n) for n in archive.namelist()))
            result = subprocess.check_output([sys.executable, "-I", str(a), "synthetic-cli"], cwd=two, timeout=10)
            self.assertEqual(result.strip(), b"synthetic-cli")
            with self.assertRaises(FileExistsError):
                build(src, one)
            self.assertEqual(a.read_bytes(), original)

    def test_missing_source_does_not_leave_artifact(self):
        with TemporaryDirectory() as td:
            root = Path(td)
            src = self.fixture(root)
            (src/"amadeus/p9_pilot_state.py").unlink()
            with self.assertRaises(FileNotFoundError):
                build(src, root)
            self.assertFalse((root/FILENAME).exists())
