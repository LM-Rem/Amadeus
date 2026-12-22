"""ECS45: fixed distribution, service safety and optional non-root Linux lifecycle."""
import contextlib
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import secrets
import select
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile

from tools import build_ecs_service_rehearsal as kit
from tools import build_web_host_candidate as inner
from tools import check_web_restore as gate


def load_from(path):
    spec = importlib.util.spec_from_file_location("ecs45_test_probe", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@contextlib.contextmanager
def running(root, env):
    # Real launcher, actual frozen ZIP, no service installation, no change to /etc.
    with subprocess.Popen([sys.executable, "-I", "-B", "-X", "utf8", str(root/"service.py")],
                          cwd=root, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                          encoding="utf-8") as proc:
        try:
            ready, _, _ = select.select([proc.stdout], [], [], 12)
            first = proc.stdout.readline() if ready else ""
            if "https://127.0.0.1:18767/" not in first:
                if ready:
                    proc.wait(2)
                    first += proc.stdout.read()
                raise AssertionError("our own synthetic process did not bind fixed loopback: " + first[:2500])
            yield
        finally:
            if proc.poll() is None:
                proc.terminate()
            try:
                proc.wait(5)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(5)


class ECSRehearsal(unittest.TestCase):
    @unittest.skipUnless(kit.FROZEN.is_file(), "optional frozen #31 ZIP not present")
    def test_deterministic_pinned_whitelist(self):
        raw = kit.package(kit.FROZEN)
        self.assertEqual(raw, kit.package(kit.FROZEN))
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            self.assertEqual(set(archive.namelist()), {
                "RUNBOOK.md", "Amadeus-Web-Host-Candidate.zip", "amadeus-ecs45.service", "prepare.sh",
                "service.py", "probe.py", "backup.sh", "build_web_host_candidate.py", "check_web_restore.py"})
            self.assertEqual(hashlib.sha256(archive.read(inner.BUNDLE_NAME)).hexdigest(), kit.FROZEN_SHA)
            self.assertTrue(all(i.date_time == (1980, 1, 1, 0, 0, 0) for i in archive.infolist()))

    def test_refuse_wrong_frozen(self):
        with tempfile.TemporaryDirectory() as raw:
            sample = Path(raw)/"other.zip"
            sample.write_bytes(b"not the pinned zip")
            with self.assertRaisesRegex(ValueError, "not the frozen"):
                kit.package(sample)

    def test_service_defaults_are_manual_private_and_resource_limited(self):
        unit = kit.SOURCES["amadeus-ecs45.service"].read_text(encoding="utf-8").splitlines()
        for required in ("DynamicUser=yes", "StateDirectoryMode=0700", "MemoryMax=256M", "CPUQuota=100%",
                         "IPAddressDeny=any", "IPAddressAllow=127.0.0.1/32",
                         "NoNewPrivileges=yes", "ProtectSystem=strict", "Restart=no"):
            self.assertIn(required, unit)
        self.assertNotIn("[Install]", unit)
        self.assertFalse(any("0.0.0.0" in l or l.startswith("Environment=") for l in unit))

    @unittest.skipUnless(sys.platform == "linux" and hasattr(os, "geteuid") and os.geteuid() != 0
                         and shutil.which("openssl") and shutil.which("systemd-analyze") and kit.FROZEN.is_file(),
                         "requires optional frozen ZIP, preinstalled OpenSSL and nonroot Linux")
    def test_actual_service_restart_cold_backup_and_refuse_stale_copy(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            with zipfile.ZipFile(io.BytesIO(kit.package(kit.FROZEN))) as packaged:
                packaged.extractall(out)
            subprocess.run(["systemd-analyze", "verify", str(out/"amadeus-ecs45.service")],
                           check=True, timeout=30, capture_output=True)
            for script in ("prepare.sh", "backup.sh"):
                subprocess.run(["sh", "-n", str(out/script)], check=True, timeout=5)
            inner.check(out/inner.BUNDLE_NAME, sha256=kit.FROZEN_SHA, extract=out/"frozen")
            creds, state = out/"credentials", out/"state"
            creds.mkdir(mode=0o700)
            state.mkdir(mode=0o700)
            local = {**os.environ, "CREDENTIALS_DIRECTORY": str(creds), "STATE_DIRECTORY": str(state)}
            subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "2",
                            "-subj", "/CN=127.0.0.1", "-addext", "subjectAltName=IP:127.0.0.1",
                            "-keyout", str(creds/"key.pem"), "-out", str(creds/"cert.pem")],
                           check=True, timeout=30, capture_output=True)
            (creds/"password").write_text(secrets.token_hex(32)+"\n", encoding="ascii")
            probe = load_from(out/"probe.py").probe
            db = state/"rehearsal.sqlite3"
            def copy_into(name):
                backup = out/name
                backup.mkdir()
                for path in (db, db.with_name(db.name+".sync.sqlite3")):
                    shutil.copyfile(path, backup/path.name)
                return backup/db.name
            with running(out, local):
                pass
            stale = copy_into("old")
            with running(out, local):
                duplicate = subprocess.run([sys.executable, "-I", "-B", str(out/"service.py")], cwd=out,
                                           env=local, capture_output=True, timeout=5)
                self.assertNotEqual(duplicate.returncode, 0, "duplicate live listener must fail")
                probe("write", creds)
            with running(out, local):
                probe("read", creds)
            anchor = out/"latest-checkpoint.json"
            anchor.write_text(json.dumps(gate.record(db, trusted_stopped_source=True)), encoding="utf-8")
            self.assertEqual(gate.check(copy_into("fresh"), anchor)["status"], "verified_offline_candidate")
            with self.assertRaises(gate.RestoreRefusal):
                gate.check(stale, anchor)


if __name__ == "__main__":
    unittest.main()
