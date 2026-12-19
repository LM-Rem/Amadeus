from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

from amadeus.windows_release_policy import REQUIRED, allowed_member
from tools.build_windows_preview import build


class WindowsPreviewBuildTest(unittest.TestCase):
    def fill(self, root):
        for name in REQUIRED:
            path=root/name
            path.parent.mkdir(parents=True,exist_ok=True)
            path.write_bytes(name.encode("utf-8"))

    def test_deterministic_manifest_and_no_overwrite(self):
        with TemporaryDirectory() as a, TemporaryDirectory() as b:
            built=[]
            for base in (Path(a),Path(b)):
                self.fill(base)
                (base/"models").mkdir()
                (base/"models"/"ignore.py").write_bytes(b"secret")
                (base/"amadeus"/"unexpected.py").write_bytes(b"not allowlisted")
                out,m=build(base,"0.1.0-preview.1")
                with ZipFile(out) as z:
                    self.assertEqual(set(z.namelist()),REQUIRED | {"manifest.json"})
                    self.assertEqual(json.loads(z.read("manifest.json")),m)
                    for item in m["files"]:
                        data=z.read(item["path"])
                        self.assertEqual((len(data),sha256(data).hexdigest()),(item["size"],item["sha256"]))
                built.append(out.read_bytes())
                with self.assertRaises(FileExistsError):
                    build(base,"0.1.0-preview.1")
                self.assertEqual(out.read_bytes(),built[-1])
            self.assertEqual(*built)

    def test_rejects_unsafe_names_version_and_missing_payload(self):
        for path in ("AMadeus.cmd","amadeus/p9_lab.py","amadeus/../README.md","userdata/p1.sqlite3"):
            self.assertFalse(allowed_member(path))
        with TemporaryDirectory() as tmp:
            root=Path(tmp)
            with self.assertRaises(ValueError):
                build(root,"../untested")
            with self.assertRaisesRegex(ValueError,"缺少"):
                build(root,"0.1.0-preview.1")
            self.assertFalse((root/"build").exists())

    @unittest.skipUnless(os.name=="nt","Windows NTFS junction")
    def test_rejects_real_junction(self):
        with TemporaryDirectory() as tmp, TemporaryDirectory() as outside:
            root=Path(tmp)
            self.fill(root)
            target=root/"clients"
            result=subprocess.run(["cmd.exe","/d","/c","mklink","/J",str(target),outside],capture_output=True)
            self.assertEqual(result.returncode,0)
            try:
                with self.assertRaises(ValueError):
                    build(root,"0.1.0-preview.1")
                self.assertFalse((root/"build").exists())
            finally:
                target.rmdir()

