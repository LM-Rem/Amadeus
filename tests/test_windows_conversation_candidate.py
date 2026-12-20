from hashlib import sha256
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from zipfile import ZipFile

from tools import build_windows_conversation_candidate as m


class CandidateTest(TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.out = self.root/"out"
        self.out.mkdir()
        self.pins = {}
        def source(path, text):
            p=self.root/path
            p.parent.mkdir(exist_ok=True,parents=True)
            p.write_bytes(text)
        for name in m.PINS:
            data=("synthetic "+name).encode()
            source(Path("build/windows-preview")/name,data)
            self.pins[name]=sha256(data).hexdigest()
        for name,rel in m.PROBES.items():
            source(rel,("synthetic "+name).encode())
        source("doc/Windows-桌面对话候选.md",b"demo")
        source("deploy/windows-conversation/"+m.PREFIX+".cmd",b"@echo off\n")
        self.addCleanup(patch.stopall)
        patch.dict(m.PINS,self.pins,clear=True).start()

    def test_allowlisted_deterministic_and_no_overwrite(self):
        p=m.build(self.root,self.out)
        with ZipFile(p) as z:
            self.assertEqual(set(z.namelist()),set(m.PINS)|{"SHA256SUMS","README.md",m.PREFIX+".cmd",m.PREFIX+".pyz"})
            self.assertEqual(z.read(m.PREFIX+".cmd"),b"@echo off\r\n")
            sums=z.read("SHA256SUMS").decode().splitlines()
            self.assertEqual(sums,[sha256(z.read(n)).hexdigest()+"  "+n for n in sorted(set(z.namelist())-{"SHA256SUMS"})])
            with ZipFile(BytesIO(z.read(m.PREFIX+".pyz"))) as inner:
                self.assertEqual(set(inner.namelist()),set(m.PROBES))
        with self.assertRaises(FileExistsError):
            m.build(self.root,self.out)
        b=self.root/"other"; b.mkdir()
        self.assertEqual(p.read_bytes(),m.build(self.root,b).read_bytes())

    def test_mismatched_preview_does_not_publish(self):
        (self.root/"build/windows-preview"/next(iter(m.PINS))).write_bytes(b"wrong version")
        with self.assertRaisesRegex(ValueError,"digest"):
            m.build(self.root,self.out)
        self.assertEqual(list(self.out.iterdir()),[])
