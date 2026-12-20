from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

from tools.build_p9_editor_ops import EDITOR, EDITOR_SHA256, FILENAME, KIND, ROOT, SOURCES, build


class EditorOpsPackageTest(unittest.TestCase):
    def setUp(self):
        folder=TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root=Path(folder.name).resolve()
        self.src=root/"src"
        self.one=root/"one"
        self.two=root/"two"
        self.one.mkdir()
        self.two.mkdir()
        for name,path in SOURCES.items():
            target=self.src/path
            target.parent.mkdir(parents=True,exist_ok=True)
            target.write_bytes((ROOT/path).read_bytes() if name=="pilotctl.py" else b"fixture")
        (self.src/"private.key").write_bytes(b"not for packaging")
        self.digest=sha256(b"fixture").hexdigest()

    def test_exact_deterministic_entries_and_variant_lock(self):
        a=build(self.src,self.one,expected_bundle=self.digest)
        b=build(self.src,self.two,expected_bundle=self.digest)
        before=a.read_bytes()
        self.assertEqual(before,b.read_bytes())
        with ZipFile(a) as pkg:
            self.assertEqual(pkg.namelist(),sorted((*SOURCES,"manifest.json")))
            self.assertEqual(json.loads(pkg.read("manifest.json")),
                             {"schema":1,"kind":KIND,"files":{n:sha256(pkg.read(n)).hexdigest() for n in SOURCES}})
            script=pkg.read("pilotctl.py").decode()
            self.assertIn(EDITOR_SHA256,script)
            self.assertIn('MARKER = ".p9-editor-ops.json"',script)
            self.assertIn('"scope")!="reschedule-appointment-v1"',script)
            self.assertEqual(script.count('"--editor-cert",editor_material(root)'),2)
            self.assertNotIn("p9-pilot-ops",script)
            self.assertNotIn("Amadeus-P9-Pilot.pyz",script)
        with self.assertRaises(FileExistsError):
            build(self.src,self.one,expected_bundle=self.digest)
        self.assertEqual(a.read_bytes(),before)

    def test_wrong_editor_or_controller_never_publishes(self):
        with self.assertRaisesRegex(ValueError,"#64"):
            build(self.src,self.one)
        (self.src/SOURCES["pilotctl.py"]).write_bytes(b"unreviewed controller")
        with self.assertRaisesRegex(ValueError,"#56"):
            build(self.src,self.one,expected_bundle=self.digest)
        self.assertFalse((self.one/FILENAME).exists())
