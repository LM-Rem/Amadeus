"""Synthetic, offline plan preparation. No live service or credentials."""
from base64 import b64encode
from contextlib import closing, redirect_stdout
from hashlib import sha256
from io import StringIO
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from amadeus import qq_sticker_review as review
from amadeus.qq_catalog_admin import CatalogError, operate, credentials_lock
from amadeus.qq_media import _chunk
from amadeus.web_admin_stickers import StickerAdmin
from tests.test_qq_catalog179 import png, chunk, put


class Review205Tests(unittest.TestCase):
    def setUp(self):
        base = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.state, self.cred, self.box = [base / n for n in ("state", "credentials", "review")]
        for p in (self.state, self.cred, self.box):
            p.mkdir(0o700)
        self.cfg = dict(version=1, enabled=True, owner_openid="owner_no_disclosure", app_id="app_no_disclosure",
                        allow_voice=True, allow_proactive=True, cloud_daily=True, sticker_map={})
        self.config = self.cred / "qq-config.json"
        self.setconfig()
        # Only allowed config name may be opened: there is no app secret, quota or message DB.
        source = base / "source.png"
        put(source, png(extra=chunk(b"tEXt", b"author\0HIDDEN_SAMPLE")))
        operate(self.state, self.cred, "add", sid="hello", source=source, label="旧表情")
        self.admin = StickerAdmin(self.state, self.cred)
        self.rev = self.admin.handle({"action":"list"})["revision"]

    def setconfig(self):
        put(self.config, json.dumps(self.cfg).encode())

    def stage(self, action, **kwargs):
        self.rev = self.admin.handle(dict(action=action, revision=self.rev, **kwargs))["revision"]

    def add(self):
        self.stage("add", id="smile", label="微笑", mime="image/png",
                   data=b64encode(png(extra=chunk(b"tEXt", b"private\0DO_NOT_COPY"))).decode())
        self.stage("map", id="smile", face="smile")

    def prepare(self):
        return review.prepare(self.state, self.cred, self.box, self.rev)

    def check(self, digest):
        return review.check(self.state, self.cred, self.box, self.rev, digest)

    def test_actual_staged_to_review_and_cli_check_no_other_writes(self):
        self.add()
        self.stage("describe", id="hello", label="打招呼")
        def snap():
            return {p:sha256(p.read_bytes()).hexdigest() for d in (self.state, self.cred)
                    for p in d.rglob("*") if p.is_file()}
        old = snap()
        args = ["--state",str(self.state),"--credentials",str(self.cred),"--reviews",str(self.box),
                "--revision",self.rev]
        with redirect_stdout(StringIO()) as output:
            self.assertEqual(review.main(["prepare", *args]), 0)
        r = json.loads(output.getvalue())
        doc, = self.box.glob("*.json")
        self.assertEqual(sha256(doc.read_bytes()).hexdigest(), r["sha256"])
        with redirect_stdout(StringIO()) as output:
            self.assertEqual(review.main(["check", *args, "--sha256", r["sha256"]]), 0)
        self.assertEqual(json.loads(output.getvalue())["status"], "current_not_published")
        got = self.prepare()
        self.assertEqual(got["sha256"], r["sha256"])
        self.assertEqual(got["plan"]["added"], ["smile"])
        self.assertEqual(got["plan"]["changed"], ["hello"])
        self.assertEqual(got["plan"]["after"][1]["faces"], ["smile"])
        for hidden in (b"HIDDEN_SAMPLE", b"DO_NOT_COPY", b"owner_no_disclosure", b"app_no_disclosure",
                       b"allow_proactive", b".png", b"PNG", b"base64"):
            self.assertNotIn(hidden, doc.read_bytes())
        self.assertEqual(old, snap())
        if os.name == "posix":
            self.assertEqual(doc.stat().st_mode & 0o077, 0)

    def test_noop_no_draft_rejected_even_with_active_token(self):
        with self.assertRaisesRegex(ValueError, "no_staged|exact_draft"):
            self.prepare()
        self.stage("describe", id="hello", label="旧表情")
        with self.assertRaisesRegex(ValueError, "no_sticker_changes"):
            self.prepare()
        self.assertFalse(list(self.box.iterdir()))

    def test_reopening_and_aba_same_legacy_revision_rechecks_content(self):
        self.stage("describe", id="hello", label="第一版")
        digest = self.prepare()["sha256"]
        rev = self.rev
        self.stage("discard", confirm="discard")
        self.stage("describe", id="hello", label="另一版")
        self.assertEqual(rev, self.rev)  # legacy CAS is base + counter, not a content hash
        with self.assertRaisesRegex(ValueError, "plan_no_longer_current"):
            self.check(digest)

    def test_actual_remove_verified_and_previous_config_change_refused(self):
        self.stage("remove", id="hello", confirm="hello")
        r = self.prepare()
        self.assertEqual(r["plan"]["removed"], ["hello"])
        self.assertEqual(r["plan"]["after"], [])
        self.assertTrue(json.loads(self.config.read_bytes())["cloud_daily"])
        self.cfg.update(allow_proactive=False)
        self.setconfig()
        with self.assertRaisesRegex(ValueError, "plan_no_longer_current"):
            self.check(r["sha256"])
        self.cfg["sticker_map"] = {"smile":"missing"}
        self.setconfig()
        with self.assertRaisesRegex(ValueError, "inconsistent_active_catalog"):
            self.prepare()

    def test_stale_draft_revision_base_and_active_pixels(self):
        self.add()
        old = self.rev
        r = self.prepare()
        self.stage("describe", id="smile", label="不同标签")
        with self.assertRaisesRegex(ValueError, "sticker_draft_changed"):
            review.check(self.state,self.cred,self.box,old,r["sha256"])
        r = self.prepare()
        existing, = (self.state/"qq-stickers").iterdir()
        import zlib
        raw = png()
        modified = raw[:33] + _chunk(b"IDAT",zlib.compress((b"\x00" + b"\x22"*6)*2)) + _chunk(b"IEND", b"")
        put(existing, modified)
        with self.assertRaisesRegex(ValueError, "plan_no_longer_current"):
            self.check(r["sha256"])
        operate(self.state, self.cred, "describe", sid="hello", label="现用已改")
        with self.assertRaisesRegex(ValueError, "sticker_draft_changed"):
            self.prepare()

    def test_bad_pixels_or_duplicate_mapping_never_approved(self):
        self.add()
        with closing(sqlite3.connect(self.admin.path)) as db, db:
            db.execute("UPDATE image SET pixels=?", (png(extra=chunk(b"tEXt",b"test\0corrupt")),))
        with self.assertRaisesRegex(ValueError, "unexpected_sticker_metadata"):
            self.prepare()
        with closing(sqlite3.connect(self.admin.path)) as db, db:
            db.execute("UPDATE image SET pixels=?", (png(),))
            rows=json.loads(db.execute("SELECT rows FROM draft").fetchone()[0])
            rows["hello"]["faces"]=["smile"]
            db.execute("UPDATE draft SET rows=?", (json.dumps(rows),))
        with self.assertRaisesRegex(ValueError, "invalid_catalog_mapping"):
            self.prepare()
        self.assertEqual(list(self.box.iterdir()), [])

    def test_under_lock_quiescence_output_isolation_and_no_replacement(self):
        self.add()
        with self.assertRaisesRegex(ValueError,"separate_review"):
            review.prepare(self.state,self.cred,self.cred,self.rev)
        with credentials_lock(self.cred), self.assertRaisesRegex(ValueError, "catalog_busy"):
            self.prepare()
        # Simulate an unresolved journal marker; don't open or attempt recovery.
        marker=Path(str(self.admin.path)+"-journal")
        put(marker,b"fixture")
        with self.assertRaisesRegex(ValueError, "draft_not_quiescent"):
            self.prepare()
        marker.unlink()
        digest = self.prepare()["sha256"]
        path=self.box/f"sticker-review-{digest}.json"
        path.write_bytes(b"edited")
        with self.assertRaisesRegex(ValueError, "content_mismatch"):
            self.check(digest)
        with self.assertRaisesRegex(ValueError, "content_mismatch"):
            self.prepare()
        self.assertEqual(path.read_bytes(), b"edited")
        with self.assertRaisesRegex(ValueError, "exact_plan_digest"):
            self.check("../other")

    def test_interrupted_output_does_not_install_or_register_anything(self):
        self.add()
        with patch("amadeus.qq_sticker_review.os.link",side_effect=OSError("synthetic unsupported filesystem")):
            with self.assertRaises(OSError):
                self.prepare()
        self.assertEqual(list(self.box.iterdir()), [])
        self.assertEqual(self.admin.handle({"action":"list"})["revision"], self.rev)
        self.assertEqual(self.admin.handle({"action":"list"})["active"][0]["id"], "hello")
