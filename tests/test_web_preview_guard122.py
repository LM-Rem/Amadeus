"""All inputs are synthetic; no service settings or existing data are opened."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from amadeus.web_preview_guard import guard_preview_directory as guard, PreviewDirectoryRefused, MARK


class PreviewOwnership122(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(prefix="amadeus-owner122-")
        self.addCleanup(self.temp.cleanup)
        self.base=Path(self.temp.name).resolve(strict=True)
        self.state=self.base/"preview"

    def test_marked_reopen_no_replace(self):
        with guard(self.state) as st:
            self.assertEqual(st,self.state)
        marker=(self.state/MARK).read_bytes()
        self.assertNotIn(str(self.state).encode(),marker)
        with guard(self.state) as st:
            self.assertEqual(st,self.state)
        self.assertEqual((self.state/MARK).read_bytes(),marker)

    def test_nonempty_unmarked_unchanged_even_if_amf1_shaped(self):
        self.state.mkdir(mode=0o700)
        items={"cloud.db":b"synthetic sqlite placeholder","cloud.db.sync.sqlite3":b"separate mock ledger",
               "live_sessions.json":b"pretend sessions","live_settings.json":b"pretend settings"}
        for name, data in items.items(): (self.state/name).write_bytes(data)
        with self.assertRaisesRegex(PreviewDirectoryRefused,"unmarked_nonempty"):
            with guard(self.state): self.fail("never opened")
        self.assertEqual({f.name:f.read_bytes() for f in self.state.iterdir()},items)

    def test_live_preview_rejects_before_settings_or_database_open(self):
        from amadeus import web_live_preview as preview
        self.state.mkdir(mode=0o700)
        (self.state/"live_sessions.json").write_bytes(b"synthetic opaque bytes unchanged")
        prev=(self.state/"live_sessions.json").read_bytes()
        with patch.object(preview.providers,"LiveSettingsStore",side_effect=AssertionError("settings accessed")), \
                patch.object(preview.gate,"_Pair",side_effect=AssertionError("db accessed")):
            with self.assertRaises(PreviewDirectoryRefused):
                with preview.open_preview(self.state,"synthetic-guarded-password-122",
                                          self.base/"no-cert",self.base/"no-key"):
                    self.fail("never opened")
        self.assertEqual((self.state/"live_sessions.json").read_bytes(),prev)
        self.assertEqual(list(self.state.iterdir()),[self.state/"live_sessions.json"])

    def test_marker_not_portable_to_other_directories(self):
        with guard(self.state): pass
        foreign=self.base/"foreign"
        foreign.mkdir(mode=0o700)
        shutil.copyfile(self.state/MARK,foreign/MARK)
        (foreign/"live_settings.json").write_bytes(b"synthetic not touched")
        with self.assertRaisesRegex(PreviewDirectoryRefused,"invalid_preview_marker"):
            with guard(foreign): self.fail("copied claim")
        self.assertEqual((foreign/"live_settings.json").read_bytes(),b"synthetic not touched")

    def test_two_processes_exclusive_and_release(self):
        script=("from amadeus.web_preview_guard import guard_preview_directory,PreviewDirectoryRefused\n"
                "import sys\ntry:\n with guard_preview_directory(sys.argv[1]): pass\n"
                "except PreviewDirectoryRefused as e:\n print(str(e)); sys.exit(23)\n")
        def child():
            return subprocess.run([sys.executable,"-B","-c",script,str(self.state)],capture_output=True,
                                  text=True,timeout=15,check=False)
        with guard(self.state):
            r=child()
            self.assertEqual((r.returncode,r.stdout.strip()),(23,"preview_directory_in_use"),r.stderr)
        self.assertEqual(child().returncode,0)

    def test_existing_target_or_ancestors_with_restore_markers_refused(self):
        self.state.mkdir(mode=0o700)
        for name in ("INSPECTION_ONLY","recovery119.binding","latest119.json"):
            marker=self.state/name
            marker.write_bytes(b"synthetic marker")
            for candidate in (self.state,self.state/"subdir"):
                with self.assertRaisesRegex(PreviewDirectoryRefused,"foreign_or_recovery"):
                    with guard(candidate): self.fail("foreign data")
            self.assertFalse((self.state/"subdir").exists())
            self.assertEqual(marker.read_bytes(),b"synthetic marker")
            marker.unlink()

    def test_hardlinked_payload_or_marker_and_partial_pair_refused(self):
        outside=self.base/"sentinel"
        outside.write_bytes(b"synthetic outsider")
        with guard(self.state): pass
        try:
            os.link(outside,self.state/"live_sessions.json")
        except OSError:
            self.skipTest("hardlinks unavailable on test filesystem")
        with self.assertRaisesRegex(PreviewDirectoryRefused,"unexpected_preview_state"):
            with guard(self.state): self.fail()
        self.assertEqual(outside.read_bytes(),b"synthetic outsider")
        (self.state/"live_sessions.json").unlink()
        (self.state/"cloud.db").touch()
        with self.assertRaisesRegex(PreviewDirectoryRefused,"incomplete_preview"):
            with guard(self.state): self.fail()
        os.link(self.state/MARK,self.base/"copied-marker")
        with self.assertRaisesRegex(PreviewDirectoryRefused,"invalid_preview_marker"):
            with guard(self.state): self.fail()

    def test_alias_checked_before_new_leaf_or_marker_is_created(self):
        self.state.mkdir(mode=0o700)
        alias=self.base/"alias"
        try:
            alias.symlink_to(self.state,target_is_directory=True)
        except OSError:
            self.skipTest("symlinks unavailable on test filesystem")
        with self.assertRaisesRegex(PreviewDirectoryRefused,"preview_path_alias"):
            with guard(alias/"child"): self.fail("aliased path")
        self.assertFalse((self.state/"child").exists())
        self.assertFalse((self.state/MARK).exists())

    def test_real_synthetic_preview_reopens_its_own_session_and_agenda(self):
        import ssl
        from uuid import uuid4
        from amadeus import web_live_preview as preview
        from research.clients.web_host_smoke import Client,make_certificate
        from tests.test_web_lan import _OPENSSL
        from tests.test_web_transport import _serve
        if not _OPENSSL: self.skipTest("requires test OpenSSL")
        cert,key=make_certificate(_OPENSSL,self.base)
        pw="synthetic-live-preview-122"
        def opening(port=0):
            return preview.open_preview(self.state,pw,cert,key,port=port,avatar_pack=self.base/"absent-role")
        with opening() as (server,_), _serve(server):
            port=server.server_port
            c=Client(port,ssl.create_default_context(cafile=str(cert)))
            c.login(pw,"preview122")
            c.api("agenda",{"op_id":str(uuid4()),"title":"synthetic preserved","date":"2027-02-03"})
        with opening(port) as (server,_), _serve(server):
            self.assertEqual(c.api("state")["agenda"][0]["title"],"synthetic preserved")

    def test_current_linux_service_does_not_adopt_a_preview_dir(self):
        if not sys.platform.startswith("linux") or os.geteuid()==0:
            self.skipTest("Linux service only")
        from amadeus import web_daily_live as live
        with guard(self.state): pass
        creds=self.base/"synthetic-empty-creds"
        creds.mkdir(mode=0o700)
        with self.assertRaisesRegex(ValueError,"preview"):
            with live.open_live_service(self.state,creds,port=0,verify_dns=False): self.fail("preview data")
        self.assertEqual({p.name for p in self.state.iterdir()},{MARK})

