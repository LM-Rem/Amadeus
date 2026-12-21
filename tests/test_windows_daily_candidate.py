from ast import literal_eval, parse
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from zipfile import ZipFile

from amadeus.windows_release_policy import REQUIRED
from tools import build_windows_daily_candidate as daily


class DailyCandidateTests(TestCase):
    def setUp(self):
        # A curated code-only fixture; no home directory, app profiles or device.
        self.temp = TemporaryDirectory(prefix=".daily-unit-", dir=daily.output_base(daily.ROOT))
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        names = set(REQUIRED) | set(daily.FRAMING) | set(daily.PROBES.values()) | {
            "amadeus/windows_release.py", "amadeus/windows_release_policy.py", daily.GUIDE,
            f"deploy/windows-conversation/{daily.PREFIX}.cmd"}
        for name in sorted(names):
            daily.put(self.root/name, daily.preview._read_member(daily.ROOT/name))
        # The fixture snapshots today's manager; the production .107 tuple is
        # deliberately frozen and tested separately against its actual bytes.
        anchored = self.root/"reviewed-manager"
        for rel in ("amadeus/__init__.py","amadeus/windows_release.py","amadeus/windows_release_policy.py"):
            daily.put(anchored/rel,(self.root/rel).read_bytes())
        manager = daily.preview.build_manager(anchored,daily.VERSION)
        manager_pin = patch.dict(daily.PINS,{daily.MANAGER:daily.digest(manager.read_bytes())})
        manager_pin.start()
        self.addCleanup(manager_pin.stop)
        self.expected = daily.generate(self.root, inspect=True)

    def test_reviewed_source_and_standard_pair_reproducible(self):
        with patch.dict(daily.PINS, {daily.BUNDLE:self.expected}):
            inner, manager, outer = daily.generate(self.root)
            self.assertEqual(inner.parent, self.root/"build/windows-preview")
            self.assertEqual(manager.parent, inner.parent)
            stamps = [(p.stat().st_mtime_ns, daily.digest(p.read_bytes())) for p in (inner, manager, outer)]
            self.assertEqual(daily.generate(self.root), (inner, manager, outer))
            self.assertEqual(stamps, [(p.stat().st_mtime_ns, daily.digest(p.read_bytes())) for p in (inner, manager, outer)])
            with ZipFile(outer) as z, ZipFile(BytesIO(z.read(daily.PREFIX+".pyz"))) as checker:
                self.assertEqual(z.read(inner.name), inner.read_bytes())
                self.assertEqual(z.read(manager.name), manager.read_bytes())
                self.assertEqual(set(checker.namelist()), set(daily.previous.PROBES)|{"release_pins.py"})
                values = {v.targets[0].id:literal_eval(v.value) for v in parse(checker.read("release_pins.py")).body}
                self.assertEqual(values, {"VERSION":daily.VERSION, "PINS":{n:daily.PINS[n] for n in (daily.BUNDLE, daily.MANAGER)}})
            with ZipFile(inner) as z:
                self.assertEqual({n:daily.digest(z.read(n)) for n in daily.FRAMING}, daily.FRAMING)

    def test_no_overwrite_and_no_partial_publication(self):
        base = daily.output_base(self.root)
        out = daily.directory(base/"windows-local-candidate")/daily.FILENAME
        out.write_bytes(b"existing different bundle")
        with patch.dict(daily.PINS, {daily.BUNDLE:self.expected}), self.assertRaises(FileExistsError):
            daily.generate(self.root)
        self.assertEqual(out.read_bytes(), b"existing different bundle")
        self.assertFalse((base/"windows-preview"/daily.BUNDLE).exists())
        self.assertFalse((base/"windows-preview"/daily.MANAGER).exists())

    def test_wrong_pin_wrong_framing_and_missing_mandatory_module_refused(self):
        with self.assertRaisesRegex(ValueError, "not approved"):
            daily.generate(self.root, integration="daily-integration-unit", expected="0"*64)
        (self.root/"clients/live2d/viewer.js").write_bytes(b"old fit-only viewer")
        with self.assertRaisesRegex(ValueError, "three-frame"):
            daily.generate(self.root, inspect=True)
        (self.root/"amadeus/desktop.py").unlink()
        with self.assertRaises(FileNotFoundError):
            daily.generate(self.root, inspect=True)

    def test_drift_in_manager_still_fails_closed(self):
        path=self.root/"amadeus/windows_release.py"
        path.write_bytes(path.read_bytes()+b"\n# unreviewed synthetic manager byte change\n")
        with self.assertRaisesRegex(ValueError,"Manager differs from the pinned"):
            daily.generate(self.root,inspect=True)
        self.assertFalse((self.root/"build/windows-preview"/daily.MANAGER).exists())
        self.assertFalse((self.root/"build/windows-local-candidate"/daily.FILENAME).exists())

    def test_integration_rereads_source_and_cannot_override_canonical(self):
        with self.assertRaises(ValueError):
            daily.generate(self.root, expected=self.expected)
        with self.assertRaises(ValueError):
            daily.generate(self.root, integration="../not-isolated", expected=self.expected)
        results = daily.generate(self.root, integration="daily-integration-unit", expected=self.expected)
        self.assertTrue(all(p.is_relative_to(self.root/"build/daily-integration-unit") for p in results))
        self.assertFalse((self.root/"build/windows-preview").exists())
        (self.root/"README.md").write_text("second synthetic snapshot", encoding="utf-8")
        self.assertNotEqual(daily.generate(self.root, inspect=True), self.expected)
        with self.assertRaisesRegex(ValueError, "not approved"):
            daily.generate(self.root, integration="daily-integration-unit", expected=self.expected)
        self.assertEqual(daily.digest(results[0].read_bytes()), self.expected)
