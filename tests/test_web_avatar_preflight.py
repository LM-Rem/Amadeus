"""Only synthetic bytes. No port, browser, copied model, third-party runtime or paid call."""
import json
import os
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipIf
from unittest.mock import patch
import zlib
import struct

from amadeus import web_avatar_preflight as m


def js(obj):
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def png():
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">2I5B", 1, 1, 8, 6, 0, 0, 0)) +
            chunk(b"IDAT", zlib.compress(b"\x00\x00\x00\x00\xff")) + chunk(b"IEND", b""))


class ModelPreflightTests(TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(TemporaryDirectory()))
        self.root = self.base / "fixture"
        self.root.mkdir()
        self.entry = "合成.model3.json"
        self.doc = {"Version": 3, "FileReferences": {
            "Moc": "合成.moc3", "Textures": ["合成.2048/texture_00.png"],
            "Expressions": [{"Name": "joy", "File": "./joy.exp3.json"}],
            "Motions": {"joy": [{"File": "./joy.motion3.json"}]},
            "Physics": "合成.physics3.json", "DisplayInfo": "合成.cdi3.json"},
            "Groups": [{"Target": "Parameter", "Name": "LipSync", "Ids": []}]}
        self.data = {self.entry: js(self.doc), "合成.moc3": b"MOC3" + bytes(68),
                     "合成.2048/texture_00.png": png(),
                     "joy.exp3.json": js({"Type": "Live2D Expression", "Parameters": []}),
                     "joy.motion3.json": js({"Version": 3, "Meta": {"Duration": 1.2}, "Curves": []}),
                     "合成.physics3.json": js({"Version": 3, "PhysicsSettings": []}),
                     "合成.cdi3.json": js({"Version": 3, "Parameters": [{"Id": "Param01", "Name": "左\u3000目"}]})}
        self.pins = {}
        for k, data in self.data.items(): self.put(k, data)

    def put(self, k, data):
        dest = self.root / k
        dest.parent.mkdir(exist_ok=True)
        dest.write_bytes(data)
        self.pins[k] = sha256(data).hexdigest()

    def prepare(self):
        return m.prepare(self.root, self.entry, self.pins)

    def test_disabled_and_unconfigured_do_not_read(self):
        with patch.object(m, "_read", side_effect=AssertionError("unexpected read")):
            self.assertFalse(m.prepare().summary()["configured"])
            for pins in ({}, {**self.pins, "../extra": "f"*64}):
                with self.assertRaisesRegex(ValueError, "^avatar_profile_rejected$"):
                    m.prepare(self.root, self.entry, pins)
        self.assertEqual(m.prepare().get(m.ENTRY, method="GET", same_origin=True, authorize=lambda: True).status, 404)

    def test_manifest_closure_aliases_only_no_scanning(self):
        (self.root / "not-for-browser.txt").write_bytes(b"not mapped")
        catalog = self.prepare()
        self.assertEqual(catalog.summary()["files"], len(self.pins))
        get = lambda k: catalog.get(k, method="GET", same_origin=True, authorize=lambda: True)
        r = get(m.ENTRY)
        self.assertEqual(r.status, 200)
        self.assertNotIn("合成", r.body.decode("ascii"))
        self.assertNotIn("file://", r.body.decode("ascii"))
        f = json.loads(r.body)["FileReferences"]
        names = [f["Moc"], f["Textures"][0], f["Expressions"][0]["File"], f["Motions"]["joy"][0]["File"], f["Physics"], f["DisplayInfo"]]
        self.assertEqual(len(set(names)), len(self.pins) - 1)
        self.assertEqual(get(names[1]).body, png())
        for k in [m.ENTRY, *names]:
            self.assertEqual(get(k).status, 200)
            self.assertEqual(dict(get(k).headers)["Cache-Control"], "private, no-store")
        for other in ["not-for-browser.txt", self.entry, "合成.moc3", "../", names[1] + "?q=1", "vendor/runtime.js"]:
            self.assertEqual((get(other).status, get(other).body), (404, b""))

    def test_every_resource_requires_live_session_no_cache_of_grants(self):
        bundle = self.prepare()
        enabled = True
        lookup = lambda key: bundle.get(key, method="GET", same_origin=True, authorize=lambda: enabled)
        tex = json.loads(lookup(m.ENTRY).body)["FileReferences"]["Textures"][0]
        self.assertEqual(lookup(tex).status, 200)
        enabled = False
        self.assertEqual(lookup(tex).body, b"")
        def fail():
            raise RuntimeError("stale grant")
        for method, same_origin, auth in [("HEAD", True, lambda: True), ("GET", False, lambda: True),
                                          ("GET", True, fail), ("GET", True, lambda: "yes"), ("GET", True, None)]:
            r = bundle.get(tex, method=method, same_origin=same_origin, authorize=auth)
            self.assertEqual(r.status, 404)
            self.assertEqual(dict(r.headers)["Vary"], "Cookie")
            self.assertIn("no-store", dict(r.headers)["Cache-Control"])

    def test_file_set_is_external_and_bounded(self):
        missing = dict(self.pins)
        del missing["joy.exp3.json"]
        for pins in [missing, {**self.pins, "unreferenced.json":"0"*64}, {**self.pins, self.entry: "0"*64}]:
            with self.assertRaises(ValueError):
                m.prepare(self.root, self.entry, pins)
        with patch.object(m, "MAX_TOTAL", 300):
            with self.assertRaises(ValueError):
                self.prepare()
        self.put("合成.2048/texture_00.png", b"not a PNG")
        with self.assertRaises(ValueError):
            self.prepare()

    def test_reject_unknown_external_or_noncanonical_dependencies(self):
        for path in ("https://cdn.example.org/x.moc3", "file:disk.moc3", "../fixture.moc3", "/fixture.moc3",
                     "././a.moc3", "C:\\test.moc3", "a%2fb.moc3", "x.moc3?s", "//origin/model.moc3",
                     "coN.moc3", "dir./a.moc3"):
            with self.subTest(path=path):
                self.doc["FileReferences"]["Moc"] = path
                self.put(self.entry, js(self.doc))
                with self.assertRaises(ValueError):
                    self.prepare()
        self.doc["FileReferences"]["Moc"] = "合成.moc3"
        self.doc["FileReferences"]["Motions"]["joy"][0]["Sound"] = "audio.wav"
        self.put(self.entry, js(self.doc))
        with self.assertRaises(ValueError):
            self.prepare()

    def test_no_nested_external_url_or_duplicate_manifest_key(self):
        self.put("joy.motion3.json", js({"Version": 3, "Meta": {"Sound": "https://test.invalid/a"}}))
        with self.assertRaises(ValueError):
            self.prepare()
        self.put("joy.motion3.json", self.data["joy.motion3.json"])
        self.put(self.entry, self.data[self.entry].replace(b'"Moc":', b'"Moc":"ignored","Moc":'))
        with self.assertRaises(ValueError):
            self.prepare()

    @skipIf(os.name == "nt", "ordinary symlink creation needs optional Windows privileges")
    def test_symlinks_refused_even_with_expected_bytes(self):
        k = "合成.2048/texture_00.png"
        original = self.root / k
        moved = self.base / "outside.png"
        original.rename(moved)
        original.symlink_to(moved)
        with self.assertRaises(ValueError):
            self.prepare()
