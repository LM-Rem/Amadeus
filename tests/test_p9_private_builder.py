import hashlib
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from tools import build_p9_private_editor as builder


class PrivatePortableBuilderTest(unittest.TestCase):
    def test_pinned_members_overlay_and_reproducibility(self):
        with TemporaryDirectory() as a, TemporaryDirectory() as b:
            versions=[]
            for folder in (a,b):
                root=Path(folder)
                base=root/"build/p9-editor-bundle/Amadeus-P9-Editor.pyz"
                base.parent.mkdir(parents=True)
                with ZipFile(base,"w") as z:
                    for name in builder.BASE_NAMES:
                        z.writestr(name,b"# fixture\n")
                overlay=root/builder.OVERLAY
                overlay.parent.mkdir()
                overlay.write_text("def main(): return 0\n",encoding="utf-8")
                with self.assertRaisesRegex(ValueError,"SHA-256"):
                    builder.payload(root)
                with patch.object(builder,"BASE_SHA256",hashlib.sha256(base.read_bytes()).hexdigest()):
                    artifact,digest=builder.bundle(root)
                    versions.append(digest)
                    with ZipFile(artifact) as file:
                        self.assertEqual(set(file.namelist()),set(builder.BASE_NAMES)|{builder.OVERLAY})
                        self.assertEqual(file.read("__main__.py"),builder.MAIN)
                        self.assertEqual(file.read("amadeus/p9_lab.py"),b"# fixture\n")
                    with self.assertRaises(FileExistsError):
                        builder.bundle(root)
            self.assertEqual(*versions)

