"""Exercise the installed publisher, including transient Windows errors."""
import ctypes
import hashlib
import json
import os
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from amadeus import windows_release as release
from amadeus.windows_release_policy import REQUIRED

@unittest.skipUnless(os.name == "nt", "exercises Windows non-replacing directory publication")
class PublishRetryTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory(prefix="amadeus-install-test-")
        self.addCleanup(tmp.cleanup)
        self.box = Path(tmp.name)
        self.root = self.box / "install"
        self.version = "0.1.0-preview.7"
        self.zip = self.box / "fixture.zip"
        members = sorted(REQUIRED | {"amadeus/startup_check.py", "amadeus/windows_release.py",
                                      "amadeus/windows_release_policy.py"})
        payload = b"synthetic installation fixture"
        with ZipFile(self.zip, "w") as archive:
            for name in members:
                archive.writestr(name, payload)
            index = dict(schema=1, version=self.version, files=[
                dict(path=n, size=len(payload), sha256=hashlib.sha256(payload).hexdigest()) for n in members
            ])
            archive.writestr("manifest.json", json.dumps(index))
        self.calls = []
        self.waits = []

    def run_install(self, act, waiting=None):
        real = Path.rename

        def rename(src, dest):
            if src.name != "payload" or dest.name != self.version:
                return real(src, dest)
            self.calls.append((src, dest))
            return act(src, dest, real)

        def wait(seconds):
            self.waits.append(seconds)
            if waiting:
                waiting()
        with patch.object(Path, "rename", rename), patch.object(release, "time", SimpleNamespace(sleep=wait)):
            return release.install(self.root, self.zip)

    def assert_no_stage(self):
        self.assertEqual(list((self.root / "versions").glob(".p11-stage-*")), [])

    def test_real_open_child_blocks_old_and_fixed_can_publish_after_close(self):
        real = Path.rename
        observed = []
        def locked(src, dest):
            if src.name == "payload":
                with (src / "amadeus/desktop.py").open("rb"):
                    try:
                        return real(src, dest)
                    except OSError as exc:
                        observed.append(exc.winerror)
                        raise
            return real(src, dest)
        # Compare the primitive used by the old implementation, not a particular
        # version of the production module (which may later include the fix).
        stage = self.box / "comparison" / "payload"
        stage.mkdir(parents=True)
        (stage / "amadeus").mkdir()
        (stage / "amadeus/desktop.py").write_bytes(b"synthetic")
        with self.assertRaises(PermissionError):
            locked(stage, self.box / "comparison" / self.version)
        def once(src, dest, native):
            return locked(src, dest) if len(self.calls) == 1 else native(src, dest)
        def locked_manager():
            hold = self.root / ".release-lock.sqlite3"
            conn = sqlite3.connect(hold, timeout=0)
            try:
                with self.assertRaises(sqlite3.OperationalError):
                    conn.execute("BEGIN IMMEDIATE")
            finally:
                conn.close()
        self.assertEqual(self.run_install(once, locked_manager), self.version)
        self.assertEqual(observed, [5, 5])
        self.assertGreaterEqual(len(self.calls), 2)
        self.assertGreater(len(self.waits), 0)
        self.assert_no_stage()
        self.assertEqual(release.status(self.root), {"active": None, "installed": [self.version]})
        self.assertEqual(release.activate(self.root, self.version), self.version)

    def test_persistent_five_rethrows_and_cleans(self):
        def denied(*_):
            raise ctypes.WinError(5)
        with self.assertRaises(PermissionError) as caught:
            self.run_install(denied)
        self.assertEqual(caught.exception.winerror, 5)
        self.assertEqual(len(self.calls), 5)
        self.assertEqual(self.waits, [0.05, 0.10, 0.20, 0.40])
        self.assert_no_stage()
        self.assertEqual(release.status(self.root), {"active": None, "installed": []})

    def test_target_appearing_during_wait_is_not_overwritten(self):
        def occupy():
            dest = self.calls[0][1]
            dest.mkdir()
            (dest / "owner.txt").write_bytes(b"pre-existing synthetic fixture")
        def denied(*_):
            raise ctypes.WinError(5)
        with self.assertRaises(release.ReleaseError):
            self.run_install(denied, occupy)
        dest = self.calls[0][1]
        self.assertEqual(len(self.calls), 1)
        self.assertEqual((dest / "owner.txt").read_bytes(), b"pre-existing synthetic fixture")
        self.assert_no_stage()

    def test_unrelated_errors_are_not_retried(self):
        for code in (2, 32, 112):
            with self.subTest(code=code):
                self.calls.clear()
                def fail(*_):
                    raise ctypes.WinError(code)
                with self.assertRaises(OSError) as caught:
                    self.run_install(fail)
                self.assertEqual(caught.exception.winerror, code)
                self.assertEqual(len(self.calls), 1)
                self.assertEqual(self.waits, [])
                self.assert_no_stage()

    def test_preexisting_empty_directory_is_untouched(self):
        def native(src, dest, rename):
            return rename(src, dest)
        release._owned_root(self.root, create=True)
        dest = self.root / "versions" / self.version
        dest.mkdir(parents=True)
        with self.assertRaises(release.ReleaseError):
            self.run_install(native)
        self.assertEqual(self.calls, [])
        self.assertEqual(list(dest.iterdir()), [])
        self.assert_no_stage()
