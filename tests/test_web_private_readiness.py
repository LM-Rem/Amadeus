"""Offline inventory uses generated material only; no service side effects."""
from contextlib import redirect_stdout
from io import StringIO
import json
import os
from pathlib import Path
import shutil
import socket
import sqlite3
import subprocess
from tempfile import TemporaryDirectory
import time
from unittest import TestCase, skipUnless
from unittest.mock import patch

from tools import check_web_private_readiness as r


def openssl():
    if exe := shutil.which("openssl"):
        return exe
    if git := shutil.which("git"):
        local = Path(git).parent.parent / "mingw64/bin/openssl.exe"
        if local.is_file():
            return str(local)
    return None


OPENSSL = openssl()
PASSWORD = "synthetic-host-acceptance-only"


class ReadinessTests(TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.data = self.root / "amadeus-synthetic-qa"
        self.data.mkdir()
        self.bundle = self.root / "fixture.zip"
        self.cert = self.root / "leaf.pem"
        self.key = self.root / "key.pem"
        self.enterContext(patch.dict(os.environ, {"AMADEUS_HOST_PASSWORD": PASSWORD}))

    def package(self):
        packaged = r.candidate.build(self.bundle)
        self.enterContext(patch.object(r, "RELEASE", packaged["sha256"]))

    def issue(self, san="IP:127.0.0.1", days=1):
        proc = subprocess.run(
            [OPENSSL, "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", str(days),
             "-subj", "/CN=temporary-readiness-fixture", "-addext", "subjectAltName=" + san,
             "-keyout", str(self.key), "-out", str(self.cert)],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
            cwd=self.root, timeout=30, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        self.assertEqual(proc.returncode, 0, "temporary test certificate creation failed")

    def test_default_report_no_search_network_database_or_provision(self):
        with patch.object(Path, "lstat", side_effect=AssertionError), \
             patch.object(socket, "socket", side_effect=AssertionError), \
             patch.object(sqlite3, "connect", side_effect=AssertionError), \
             redirect_stdout(StringIO()) as out:
            self.assertEqual(r.main([]), 2)
        report = json.loads(out.getvalue())
        self.assertFalse(report["materials_ready"])
        self.assertFalse(report["service_started"])
        self.assertEqual(report["checks"]["bundle"], "not_supplied")
        self.assertIn("physical_independent_host", report["not_verified"])
        self.assertNotIn(PASSWORD, out.getvalue())

    def test_only_pinned_structurally_valid_zip_no_extraction(self):
        self.package()
        names = sorted(self.root.iterdir())
        self.assertEqual(r.fixed_release(self.bundle), "recorded_zip_and_allowlist_match")
        self.assertEqual(names, sorted(self.root.iterdir()))
        self.bundle.write_bytes(b"not the recorded artifact")
        self.assertEqual(r.inspect(bundle=self.bundle)["checks"]["bundle"], "missing_or_invalid_input")

    def test_existing_real_or_synthetic_database_and_leftover_sidecars_never_opened(self):
        names = ("candidate.sqlite3", "candidate.sqlite3-wal", "candidate.sqlite3.sync", "unrelated")
        with patch.object(sqlite3, "connect", side_effect=AssertionError), \
             patch.object(Path, "open", side_effect=AssertionError):
            self.assertIn("empty_synthetic", r.fresh_dir(self.data))
            for name in names:
                p = self.data / name
                p.touch()
                self.assertEqual(r.inspect(synthetic_dir=self.data)["checks"]["data"],
                                 "synthetic_directory_not_empty")
                self.assertNotEqual(r.inspect(synthetic_dir=p)["checks"]["data"],
                                    "empty_synthetic_directory_for_new_candidate.sqlite3")
                p.unlink()
            self.assertEqual(r.inspect(synthetic_dir=self.root)["checks"]["data"],
                             "named_synthetic_directory_required")

    def test_absolute_direct_paths_and_exact_loopback_only(self):
        for host, port in (("localhost", 8767), ("0.0.0.0", 8767), ("192.168.1.3", 8767),
                           ("127.0.0.1", 80), ("127.0.0.1", 65536)):
            self.assertEqual(r.inspect(bind=host, port=port)["checks"]["scope"],
                             "exact_loopback_and_unprivileged_port_required")
        for p in ("relative", self.root / ".." / self.data.name, r"\\placeholder\share\test"):
            self.assertEqual(r.inspect(synthetic_dir=p)["checks"]["data"], "absolute_local_path_required")

    def test_key_never_opened_and_credentials_not_echoed(self):
        self.key.write_bytes(b"synthetic placeholder not a key")
        with patch.object(Path, "open", side_effect=AssertionError), \
             patch.object(r.candidate, "_read", side_effect=AssertionError):
            report = r.inspect(key=self.key)
            self.assertEqual(report["checks"]["key"], "regular_file_metadata_only")
            duplicate = r.inspect(bundle=self.key, cert=self.key, key=self.key)
            self.assertEqual(duplicate["checks"]["certificate"], "separate_files_required")
            self.assertEqual(duplicate["checks"]["bundle"], "separate_files_required")
        with patch.dict(os.environ, {"AMADEUS_HOST_PASSWORD": " " * 20}):
            self.assertEqual(r.inspect()["checks"]["credential"], "separate_host_password_required")
        self.assertNotIn(PASSWORD, json.dumps(report))
        self.assertNotIn(str(self.root), json.dumps(report))

    def test_rejects_aliased_key_without_reading(self):
        self.key.write_text("synthetic-placeholder", encoding="ascii")
        os.link(self.key, self.root / "key-copy.pem")
        self.assertEqual(r.inspect(key=self.key)["checks"]["key"], "regular_bounded_file_required")

    @skipUnless(OPENSSL, "needs installed OpenSSL to generate temporary public fixture")
    def test_complete_materials_do_not_start_a_service_or_read_private_key(self):
        self.package()
        self.issue()
        self.assertFalse(list(self.data.iterdir()))
        original = Path.open
        def tracked(path, *args, **kwargs):
            self.assertNotEqual(path, self.key)
            return original(path, *args, **kwargs)
        with patch.object(socket, "socket", side_effect=AssertionError), \
             patch.object(sqlite3, "connect", side_effect=AssertionError), \
             patch.object(Path, "open", tracked), redirect_stdout(StringIO()) as out:
            code = r.main(["--bundle", str(self.bundle), "--synthetic-dir", str(self.data),
                           "--cert", str(self.cert), "--key", str(self.key)])
        report = json.loads(out.getvalue())
        self.assertEqual(code, 0)
        self.assertTrue(report["materials_ready"])
        self.assertFalse(report["service_started"])
        self.assertIn("key_matches_leaf_and_trusted_tls_handshake", report["not_verified"])
        self.assertFalse(list(self.data.iterdir()))

    @skipUnless(OPENSSL, "needs a temporary certificate")
    def test_leaf_wrong_san_long_validity_and_stale_material_refused(self):
        for san, days, code in (("IP:192.0.2.5", 1, "loopback_only_ip_san_required"),
                                ("IP:127.0.0.1,DNS:localhost", 1, "loopback_only_ip_san_required"),
                                ("IP:127.0.0.1", 8, "current_short_lived_leaf_required")):
            self.issue(san=san, days=days)
            self.assertEqual(r.inspect(cert=self.cert)["checks"]["certificate"], code)
        self.issue()
        with patch.object(r.time, "time", return_value=time.time() + 8 * 86400):
            self.assertEqual(r.inspect(cert=self.cert)["checks"]["certificate"],
                             "current_short_lived_leaf_required")
        with self.cert.open("ab") as f:
            f.write(b"opaque extra material\n")
        self.assertEqual(r.inspect(cert=self.cert)["checks"]["certificate"], "single_public_leaf_required")

    def test_invalid_cli_input_value_never_echoed(self):
        from contextlib import redirect_stderr
        with redirect_stderr(StringIO()) as out, self.assertRaises(SystemExit):
            r.main(["--password", PASSWORD])
        self.assertNotIn(PASSWORD, out.getvalue())
