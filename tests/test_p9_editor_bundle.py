from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

from tools.build_p9_editor_bundle import FILENAME, INPUTS, ROOT, build
from tools.build_p9_pilot import ALLOWLIST


class EditorBundleTest(unittest.TestCase):
    def test_reproducible_and_no_overwrite(self):
        with TemporaryDirectory() as tmp:
            root=Path(tmp).resolve()
            other=root/"other"
            other.mkdir()
            first=build(ROOT,root)
            second=build(ROOT,other)
            before=first.read_bytes()
            self.assertEqual(before,second.read_bytes())
            with ZipFile(first) as archive:
                self.assertEqual(archive.namelist(),sorted((*ALLOWLIST,"amadeus/p9_editor.py","__main__.py")))
                self.assertTrue(all(archive.read(name)==(ROOT/relative).read_bytes()
                                    for name,relative in INPUTS.items()))
            for args in (("--help",),("client","--help"),("serve","--help"),("preflight","--help")):
                result=subprocess.run([sys.executable,"-I","-B",str(first),*args],cwd=other,
                                      stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=15)
                self.assertEqual(result.returncode,0)
                if args[0] in ("preflight","serve"):
                    self.assertIn(b"--editor-cert",result.stdout)
            with self.assertRaises(FileExistsError):
                build(ROOT,root)
            self.assertEqual(first.read_bytes(),before)

    def test_missing_source_fails_closed(self):
        with TemporaryDirectory() as tmp:
            root=Path(tmp).resolve()
            with self.assertRaises(FileNotFoundError):
                build(root,root)
            self.assertFalse((root/FILENAME).exists())
