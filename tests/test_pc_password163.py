"""Paired Windows launcher credential scope; only synthetic secrets."""
import argparse
from contextlib import contextmanager, redirect_stdout
import io
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from tools import pc_sync_entry156 as entry


@unittest.skipUnless(os.name == "nt", "Windows DPAPI only")
class Password163(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.path = self.root / entry._PASSWORD_FILE
        self.first = "synthetic only 163 - passphrase"
        self.second = "synthetic second 163 passphrase"

    def args(self, **kw):
        return argparse.Namespace(**({"reconfigure": False, "no_saved": False} | kw))

    def test_first_start_reload_and_cross_process(self):
        self.assertEqual(entry._resolve_password(self.root, self.args(), lambda _: self.first), (self.first, True))
        entry._save_password(self.root, self.first)
        self.assertNotIn(self.first.encode(), self.path.read_bytes())
        def no_prompt(_):
            self.fail("prompted despite saved credential")
        self.assertEqual(entry._resolve_password(self.root, self.args(), no_prompt), (self.first, False))
        script = "from pathlib import Path; from tools import pc_sync_entry156 as e; import sys; assert e._load_password(Path(sys.argv[1])) == 'synthetic only 163 - passphrase'"
        subprocess.run([sys.executable,"-B","-c",script,str(self.root)], check=True, capture_output=True)

    def test_reconfigure_no_saved_clear(self):
        entry._save_password(self.root, self.first)
        before = self.path.read_bytes()
        self.assertEqual(entry._resolve_password(self.root, self.args(no_saved=True), lambda _: self.second), (self.second, False))
        self.assertEqual(self.path.read_bytes(), before)
        password, save = entry._resolve_password(self.root, self.args(reconfigure=True), lambda _: self.second)
        self.assertTrue(save)
        entry._save_password(self.root, password)
        self.assertEqual(entry._load_password(self.root), self.second)
        self.assertTrue(entry._clear_password(self.root))
        self.assertFalse(entry._clear_password(self.root))
        self.assertIsNone(entry._load_password(self.root))

    def test_corruption_wrong_purpose_and_validation(self):
        from amadeus.web_pc_bridge import _dpapi_protect
        for data in (b"not a DPAPI secret", _dpapi_protect(self.first.encode())):
            self.path.write_bytes(data)
            with self.assertRaisesRegex(ValueError, "saved_password_unavailable_use_reconfigure"):
                entry._load_password(self.root)
        for invalid in ("a", " "*16, "x"*257, "x"*16+"\n"):
            with self.assertRaisesRegex(ValueError,"local_pc_password_required"):
                entry._save_password(self.root, invalid)
        entry._save_password(self.root, self.first)
        self.assertEqual(entry._load_password(self.root), self.first)

    def test_launcher_saves_only_on_success(self):
        root = self.root
        observed = []
        class Server:
            origin = "https://127.0.0.1:8786"
            def serve_forever(self): pass
        class Replica:
            @contextmanager
            def open_pc(self, directory, password, *_a, **_kw):
                observed.append(password)
                if len(observed) == 1: raise ValueError("synthetic_fail")
                yield Server()
        @contextmanager
        def tunnel(_): yield
        config = (root, {"peerPort":19855,"browserPort":8786,"model":"synthetic"}, Replica(), {}, [], "162", True)
        with patch.object(entry,"configuration",return_value=config), patch.object(entry,"Tunnel",tunnel), patch.object(sys,"argv",["launcher"]), patch.object(entry.getpass,"getpass",return_value=self.first) as prompt, redirect_stdout(io.StringIO()):
            with self.assertRaises(SystemExit): entry.main()
            self.assertFalse(self.path.exists())
            entry.main()
            self.assertTrue(self.path.exists())
            entry.main()
            self.assertEqual(prompt.call_count,2)
            self.assertEqual(observed,[self.first]*3)

if __name__ == "__main__": unittest.main()
