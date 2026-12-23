"""Offline synthetic fixtures. No operator data, network, model or production transitions."""
import contextlib
import importlib.util
import io
import json
import os
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import zlib

from amadeus import qq_catalog_admin as admin
from amadeus.qq_runtime import _stickers, read_config
from tools import qq_stickers179 as cli


def chunk(kind, data):
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))


def png(w=2, h=2, extra=b""):
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
            + extra + chunk(b"IDAT", zlib.compress((b"\x00" + b"\xff\xcc\xaa"*2)*2)) + chunk(b"IEND", b""))


def put(path, data):
    path.write_bytes(data)
    path.chmod(0o600)


class CatalogTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.state, self.creds = self.root/"state", self.root/"credentials"
        self.state.mkdir(0o700)
        self.creds.mkdir(0o700)
        self.cfg_path = self.creds/"qq-config.json"
        self.cfg = dict(version=1, enabled=True, owner_openid="synthetic_owner", app_id="app",
                        allow_voice=False, allow_proactive=False, sticker_map={})
        self.config(self.cfg)
        self.source = self.root/"私有标签.png"
        self.raw = png(extra=chunk(b"tEXt", b"author\0PRIVATE_TEST_OWNER"))
        put(self.source, self.raw)

    def config(self, cfg):
        put(self.cfg_path, json.dumps(cfg).encode())

    def runop(self, op, **kw):
        return admin.operate(self.state, self.creds, op, **kw)

    def add(self, sid="happy"):
        return self.runop("add", sid=sid, source=self.source, label="开心")

    def mounted(self):
        return _stickers(self.state, {**read_config(self.cfg_path), "auto_media": True})

    def test_empty_does_not_enable_or_build_library(self):
        self.assertEqual(self.runop("list"), {"stickers":[]})
        self.assertFalse((self.state/"qq-stickers").exists())
        self.assertFalse((self.state/"stickers.json").exists())
        self.assertFalse((self.creds/"qq-app-secret").exists())
        self.assertFalse(read_config(self.cfg_path)["auto_media"])

    def test_import_description_and_mount(self):
        before = self.cfg_path.read_bytes()
        self.add()
        self.assertEqual(self.runop("describe", sid="happy", label="开心、打招呼")["restartRequired"], False)
        catalog = self.mounted()
        saved = catalog.get("happy").data
        self.assertNotIn(b"PRIVATE_TEST_OWNER", saved)
        self.assertEqual(saved, png())
        self.assertNotIn("私有", (self.state/"stickers.json").read_text())
        self.assertEqual(before, self.cfg_path.read_bytes())
        self.assertEqual(self.runop("list"), {"stickers":[{"id":"happy","label":"开心、打招呼","faces":[]}]})
        self.assertEqual(self.source.read_bytes(), self.raw)
        self.assertIsNone(_stickers(self.state, read_config(self.cfg_path)))
        if os.name == "posix":
            self.assertEqual((self.state/"stickers.json").stat().st_mode & 0o077, 0)

    def test_map_unmap_revoke_preserve_other_flags(self):
        cfg = {**self.cfg, "allow_cloud":False, "proactive_ai":False, "auto_media":True}
        self.config(cfg)
        self.add()
        self.add("sad")
        self.runop("map", sid="happy", face="smile")
        self.runop("map", sid="sad", face="sadness")
        self.runop("unmap", face="sadness")
        self.runop("map", sid="sad", face="unhappy")
        old = self.mounted()
        self.runop("remove", sid="happy")
        self.assertEqual(json.loads(self.cfg_path.read_text()), {**cfg, "sticker_map":{"unhappy":"sad"}})
        with self.assertRaises(ValueError):
            old.get("happy")
        self.add()
        with self.assertRaises(ValueError):
            old.get("happy")
        self.assertEqual(self.mounted().get("happy").data, png())
        self.assertEqual(self.mounted().get("sad").data, png())
        self.assertEqual(self.source.read_bytes(), self.raw)

    def test_duplicate_or_invalid_id_face_or_label_does_not_overwrite(self):
        self.add()
        snapshot = (self.state/"stickers.json").read_bytes()
        for sid in ("happy", "../name", "A", "a"*33, "", "https://example.invalid/sticker"):
            with self.subTest(sid=sid), self.assertRaises(ValueError):
                self.add(sid)
        for face, sid in (("unknown", "happy"), ("joy", "absent")):
            with self.assertRaises(ValueError):
                self.runop("map", face=face, sid=sid)
        for label in ("a\nb", "x"*81):
            with self.assertRaises(ValueError):
                self.runop("describe", sid="happy", label=label)
        self.assertEqual(snapshot, (self.state/"stickers.json").read_bytes())

    def test_reject_oversize_animated_unknown_and_live2d(self):
        outside = self.root/"Live2D-kurisu"
        outside.mkdir()
        p = outside/"texture.png"
        put(p, png())
        for value in (p, self.root/".." / self.root.name/self.source.name, "https://example.invalid/file.png"):
            with self.assertRaises(ValueError):
                self.runop("add", sid="no", source=value)
        bad = self.root/"bad.png"
        for sample in (b"random", png(w=2049), png(w=2048,h=2048), self.raw+b"trailer",
                       png(extra=chunk(b"acTL", struct.pack(">II", 1, 1))), b"0"*2_097_153):
            put(bad, sample)
            with self.assertRaises(ValueError):
                self.runop("add", sid="no", source=bad)
        self.assertEqual(self.runop("list")["stickers"], [])

    def test_hardlinks_not_read_or_deleted(self):
        alias = self.root/"normal.png"
        os.link(self.source, alias)
        try:
            with self.assertRaises(ValueError):
                self.runop("add", sid="no", source=alias)
        finally:
            alias.unlink()
        self.add()
        target = self.state/"qq-stickers"/json.loads((self.state/"stickers.json").read_text())["happy"]
        os.link(target, alias)
        try:
            with self.assertRaises(ValueError):
                self.runop("remove", sid="happy")
            self.assertTrue(target.exists())
        finally:
            alias.unlink()

    def test_symlinked_parent_and_config_rejected(self):
        sub = self.root/"sub"
        try:
            sub.symlink_to(self.root, target_is_directory=True)
        except OSError:
            self.skipTest("OS does not grant creation of test symlinks")
        with self.assertRaises(ValueError):
            self.runop("add", sid="no", source=sub/self.source.name)
        self.cfg_path.unlink()
        outside = self.root/"qq-config-fake.json"
        put(outside, json.dumps(self.cfg).encode())
        self.cfg_path.symlink_to(outside)
        with self.assertRaises(ValueError):
            self.runop("list")

    def test_legacy_shared_file_revocation_keeps_other_id(self):
        root = self.state/"qq-stickers"
        root.mkdir(0o700)
        put(root/"old.png", png())
        cfg = {**self.cfg, "sticker_map":{"joy":"happy", "smile":"survivor"}}
        self.config(cfg)
        put(self.state/"stickers.json", b'{"happy":"old.png","survivor":"old.png"}')
        old = self.mounted()
        self.runop("remove", sid="happy")
        self.assertFalse((root/"old.png").exists())
        with self.assertRaises(ValueError):
            old.get("happy")
        self.assertEqual(self.mounted().get("survivor").data, png())
        self.assertEqual(json.loads(self.cfg_path.read_text())["sticker_map"], {"smile":"survivor"})

    def test_remove_after_interruption_is_resumable(self):
        self.add()
        self.runop("map", sid="happy", face="smile")
        old = self.mounted()
        original = admin._save
        def crash(path, value):
            if path == self.cfg_path:
                raise OSError("synthetic interruption")
            return original(path, value)
        with patch.object(admin, "_save", crash), self.assertRaises(OSError):
            self.runop("remove", sid="happy")
        with self.assertRaises(ValueError):
            old.get("happy")
        self.runop("remove", sid="happy")
        self.assertEqual(self.runop("list")["stickers"], [])
        self.assertEqual(json.loads(self.cfg_path.read_text())["sticker_map"], {})

    def test_invalid_index_does_not_improvise_or_touch_config(self):
        before = self.cfg_path.read_bytes()
        path = self.state/"stickers.json"
        for data in (b'{"happy":"../secret.png"}', b'{"happy":"a.png","happy":"b.png"}', b'[]'):
            put(path, data)
            with self.assertRaises(ValueError):
                self.runop("remove", sid="happy")
            self.assertEqual(path.read_bytes(), data)
        self.assertEqual(self.cfg_path.read_bytes(), before)

    def test_cross_process_config_lock(self):
        args = [sys.executable, "-B", "-X", "utf8", "-m", "tools.qq_stickers179",
                "--state", str(self.state), "--credentials", str(self.creds), "list"]
        with admin.credentials_lock(self.creds):
            res = subprocess.run(args, capture_output=True, timeout=20)
            self.assertNotEqual(res.returncode, 0)
            self.assertIn(b"catalog_busy", res.stderr)
        res = subprocess.run(args, capture_output=True, timeout=20)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(json.loads(res.stdout), {"stickers":[]})

    def test_capacity_checks_do_not_overwrite_other_entries(self):
        manifest = {f"item{i}": f"old{i}.png" for i in range(32)}
        put(self.state/"stickers.json", json.dumps(manifest).encode())
        with self.assertRaises(ValueError):
            self.add()
        cfg = {**self.cfg, "sticker_map": {f"old{i}": f"item{i}" for i in range(10)}}
        self.config(cfg)
        with self.assertRaises(ValueError):
            self.runop("map", sid="item1", face="joy")
        self.assertEqual(json.loads(self.cfg_path.read_text()), cfg)
        self.assertEqual(json.loads((self.state/"stickers.json").read_text()), manifest)

    def test_refused_publish_does_not_leave_staged_image(self):
        real = admin._save
        def err(path, value):
            if path.name == "stickers.json":
                raise OSError("synthetic disk full")
            return real(path, value)
        with patch.object(admin, "_save", err), self.assertRaises(OSError):
            self.add()
        self.assertEqual(self.runop("list")["stickers"], [])
        self.assertFalse(list((self.state/"qq-stickers").iterdir()))
        self.assertEqual(self.source.read_bytes(), self.raw)

    def test_prepare_without_config_is_clean_and_no_clobber(self):
        out = self.root/"share.png"
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            cli.main(["prepare", str(self.source), str(out)])
        self.assertEqual(json.loads(output.getvalue())["status"], "prepared")
        self.assertEqual(out.read_bytes(), png())
        with self.assertRaises(ValueError):
            admin.prepare(self.source, out)
        self.assertEqual(self.source.read_bytes(), self.raw)

    @unittest.skipUnless(importlib.util.find_spec("PIL"), "optional Pillow not installed")
    def test_jpeg_exif_and_transparent_palette_clean(self):
        from PIL import Image
        jpeg, palette = self.root/"photo.jpg", self.root/"palette.png"
        im = Image.new("RGB", (3, 7), (200, 0, 0))
        exif = Image.Exif()
        exif[315] = "PRIVATE_TEST_OWNER"
        im.save(jpeg, exif=exif)
        self.runop("add", sid="photo", source=jpeg)
        pal = im.convert("P")
        pal.save(palette, transparency=0)
        self.runop("add", sid="palette", source=palette)
        for sid in ("photo","palette"):
            clean = self.mounted().get(sid).data
            self.assertTrue(clean.startswith(b"\x89PNG"))
            self.assertNotIn(b"PRIVATE_TEST_OWNER", clean)
            with Image.open(io.BytesIO(clean)) as check:
                self.assertEqual(check.size, (3,7))


if __name__ == "__main__":
    unittest.main()
