"""Offline reproducible allowlist, explicit new code, and no superseding old review/artifacts."""
from pathlib import Path
import tempfile
import unittest
import zipfile

from tools import build_live_update129 as old, build_live_update136 as pack


class Product136(unittest.TestCase):
    def setUp(self):
        self.tmp=Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.root=self.tmp/"src";self.review=self.tmp/"new-review";self.out=self.tmp/"out"/pack.BUNDLE
        for name,file in pack.SOURCES.items():
            f=self.root/file;f.parent.mkdir(parents=True,exist_ok=True);f.write_bytes(b"# fixture source\r\n")

    def ready(self):
        pack.freeze_review(self.root,self.review)
        return pack.build(self.root,self.review,self.out)

    def test_allowlist_matches_previous_review_plus_explicit_product_members_and_no_models(self):
        self.assertSetEqual(set(pack.MEMBERS),set(old.MEMBERS)|set(pack.ADDITIONS))
        self.assertEqual(len(pack.MEMBERS),121)
        self.assertTrue(set(("amadeus/web_replica_asr.py","clients/replica116/asr134.js","clients/replica116/pc_stage133.js", "Amadeus-PC-Local.cmd",
                            "deploy/https-edge/nginx-ip.conf.in"))<=set(pack.MEMBERS))
        self.assertTrue(all(not n.startswith(("assets/","models/","data/","build/")) for n in pack.MEMBERS))
        (self.root/"settings.json").write_text("not for export");(self.root/"assets").mkdir()
        (self.root/"assets/model.moc3").write_bytes(b"sample-private-model")
        z,d=self.ready();self.assertNotIn(b"sample-private-model",z.read_bytes())
        dest=self.tmp/"fresh";r=pack.verify(z,d,extract=dest);self.assertEqual(r["payload_files"],121)
        self.assertEqual((dest/"amadeus/web_replica_dialogue.py").read_bytes(),b"# fixture source\n")
        self.assertSetEqual({p.relative_to(dest).as_posix() for p in dest.rglob("*") if p.is_file()},{*pack.MEMBERS,pack.MANIFEST})
        (self.root/"amadeus/web_replica_asr.py").write_bytes(b"# fixture source\n")
        self.assertEqual(pack.build(self.root,self.review,self.out),(z,d))

    def test_source_drift_missing_member_and_private_content_stop(self):
        self.ready();oldreview=self.review.read_bytes();oldzip=self.out.read_bytes()
        f=self.root/"clients/live_ui/visual128.js";f.write_bytes(b"changed\n")
        with self.assertRaisesRegex(ValueError,"reviewed_sources_differ"):pack.build(self.root,self.review,self.out)
        with self.assertRaisesRegex(ValueError,"existing_review_differs"):pack.freeze_review(self.root,self.review)
        self.assertEqual(oldreview,self.review.read_bytes());self.assertEqual(oldzip,self.out.read_bytes())
        f.write_bytes(b"-----BEGIN PRIVATE KEY-----")
        with self.assertRaisesRegex(ValueError,"source_content_refused"):pack.assemble(self.root)
        f.unlink()
        with self.assertRaises(FileNotFoundError):pack.assemble(self.root)

    def test_unlisted_first_party_import_and_invalid_python_rejected(self):
        f=self.root/"amadeus/web_replica_asr.py"
        f.write_bytes(b"from . import module_not_in_slot\n")
        with self.assertRaisesRegex(ValueError,"unlisted_first_party_import"):pack.assemble(self.root)
        f.write_bytes(b"def unknown (\n")
        with self.assertRaisesRegex(ValueError,"module_syntax_refused"):pack.assemble(self.root)

    def test_archive_digest_manifest_extra_file_wrong_format_and_slot_overwrite_denied(self):
        z,d=self.ready();dst=self.tmp/"new"
        with self.assertRaisesRegex(ValueError,"external_digest_mismatch"):pack.verify(z,"0"*64,extract=dst)
        self.assertFalse(dst.exists());dst.mkdir()
        with self.assertRaises(FileExistsError):pack.verify(z,d,extract=dst)
        with self.assertRaisesRegex(ValueError,"unexpected_archive_members"):old.verify(z,d)
        with zipfile.ZipFile(z) as a:payload={n:a.read(n) for n in a.namelist()}
        for err,blob in (
            ("unexpected_archive_members",pack.base._archive({**payload,"extra.txt":b"x"})),
            ("member_digest_or_manifest_mismatch",pack.base._archive({**payload,"clients/live_ui/visual128.js":b"x\n"})),
            ("noncanonical_archive",z.read_bytes()+b"trailing")
        ):
            other=self.tmp/"repacked.zip";other.write_bytes(blob)
            with self.subTest(error=err), self.assertRaisesRegex(ValueError,err):
                pack.verify(other,pack.base._sha(blob))

