from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

from tools import build_windows_local_candidate as m


class LocalCandidateTest(unittest.TestCase):
    def setUp(self):
        fixture = TemporaryDirectory()
        self.addCleanup(fixture.cleanup)
        self.root = Path(fixture.name)
        self.source = self.root/"source"
        self.pins = {}
        for name, rel in m.SOURCES.items():
            path = self.source/rel
            path.parent.mkdir(parents=True, exist_ok=True)
            data = f"test fixture for {name}\n".encode()
            path.write_bytes(data)
            if name != "README.md":
                self.pins[name] = sha256(data).hexdigest()
        self.a = self.root/"out-a"
        self.a.mkdir()
        self.b = self.root/"out-b"
        self.b.mkdir()

    def test_deterministic_flat_archive_and_no_overwrite(self):
        built = m.build(self.source,self.a,pins=self.pins)
        original = built.read_bytes()
        self.assertEqual(original,m.build(self.source,self.b,pins=self.pins).read_bytes())
        with ZipFile(built) as z:
            self.assertEqual(z.namelist(),sorted([*m.SOURCES,"SHA256SUMS"]))
            checksums = z.read("SHA256SUMS").decode().splitlines()
            self.assertEqual(checksums,[f"{sha256(z.read(name)).hexdigest()}  {name}" for name in sorted(m.SOURCES)])
        with self.assertRaises(FileExistsError):
            m.build(self.source,self.a,pins=self.pins)
        self.assertEqual(original,built.read_bytes())

    def test_modified_input_refused_before_writing(self):
        (self.source/m.SOURCES[m.WINDOWS]).write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError,"does not match"):
            m.build(self.source,self.a,pins=self.pins)
        self.assertEqual(list(self.a.iterdir()),[])

    def test_linked_input_refused(self):
        path = self.source/m.SOURCES[m.MANAGER]
        target = path.with_suffix(".other")
        path.rename(target)
        try:
            path.symlink_to(target)
        except OSError:
            self.skipTest("filesystem or privilege does not support symlinks")
        with self.assertRaises(ValueError):
            m.build(self.source,self.a,pins=self.pins)
        self.assertEqual(list(self.a.iterdir()),[])