"""Synthetic source-only #332 package tests; no credentials or installed slots."""
import io
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
import zipfile

from tools import build_live_update332 as b


@unittest.skipUnless(b.DEFAULT_BASE.is_file(), "frozen #321 archive not present")
class ReviewedPatch332Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.before = b._base_payload(b.DEFAULT_BASE)

    def setUp(self):
        self.tmp = TemporaryDirectory(prefix="amadeus-reviewed-patch332-")
        self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name).resolve()
        self.name="amadeus/web_private_tls.py"
        self.src=self.root/self.name
        self.src.parent.mkdir()
        self.src.write_bytes(self.before[self.name]+b"\n# synthetic 332 test only\n")
        self.review_file=self.root/"review.json"

    def inspect(self):
        raw,review=b.assemble(self.root,b.DEFAULT_BASE,[self.name])
        digest=b.base._sha(b.base._canonical(review))
        return raw,review,digest

    def test_review_build_verify_deterministic_and_bootstrap(self):
        raw,review,digest=self.inspect()
        self.assertEqual((raw,review,digest),self.inspect())
        # Unrelated checkout state does not enter this archive.
        (self.root/"amadeus"/"web_live_proactive.py").write_bytes(b"raise RuntimeError('not reviewed')\n")
        self.assertEqual((raw,review,digest),self.inspect())
        b.freeze_review(self.root,b.DEFAULT_BASE,[self.name],self.review_file,digest)
        dst,expected=b.build(self.root,b.DEFAULT_BASE,self.review_file,digest)
        self.assertEqual(dst.read_bytes(),raw)
        self.assertEqual((dst,expected),b.build(self.root,b.DEFAULT_BASE,self.review_file,digest))
        installed=self.root/"isolated-slot"
        report=b.verify(dst,expected,base_zip=b.DEFAULT_BASE,review_path=self.review_file,
                        review_sha256=digest,extract=installed)
        self.assertEqual(report["selected_changes"],1)
        self.assertFalse(report["startup_granted"])
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            for n in self.before:
                if n!=self.name:
                    self.assertEqual(z.read(n),self.before[n], n)
            self.assertEqual(z.read(self.name),self.src.read_bytes())
        from tools.component_control_boot282 import verify
        self.assertEqual(verify(installed,dst,expected)["release_sha256"],expected)

    def test_corrupt_base_refused(self):
        corrupt=self.root/"corrupt-base.zip"
        corrupt.write_bytes(b.DEFAULT_BASE.read_bytes()+b"unexpected trailing bytes")
        with self.assertRaisesRegex(ValueError,"external_digest_mismatch"):
            b.assemble(self.root,corrupt,[self.name])

    def test_unreviewed_selection_unchanged_duplicate_and_import_refused(self):
        for invalid in ("amadeus/web_live_proactive.py","amadeus/../web_private_tls.py","MANIFEST332.json"):
            with self.assertRaisesRegex(ValueError,"unreviewable_patch_member"):
                b.assemble(self.root,b.DEFAULT_BASE,[invalid])
        with self.assertRaisesRegex(ValueError,"duplicate_patch_member"):
            b.assemble(self.root,b.DEFAULT_BASE,[self.name,self.name])
        self.src.write_bytes(self.before[self.name])
        with self.assertRaisesRegex(ValueError,"unreviewed_source_difference"):
            self.inspect()
        self.src.write_bytes(self.before[self.name]+b"\nfrom .web_nonexistent332 import missing\n")
        with self.assertRaisesRegex(ValueError,"unlisted_first_party_import"):
            self.inspect()

    def test_wrong_review_and_changed_selected_bytes_refused(self):
        raw,review,digest=self.inspect()
        with self.assertRaisesRegex(ValueError,"external_review_digest_mismatch"):
            b.freeze_review(self.root,b.DEFAULT_BASE,[self.name],self.review_file,"0"*64)
        self.assertFalse(self.review_file.exists())
        b.freeze_review(self.root,b.DEFAULT_BASE,[self.name],self.review_file,digest)
        self.src.write_bytes(self.src.read_bytes()+b"# synthetic change after review\n")
        with self.assertRaisesRegex(ValueError,"reviewed_sources_differ"):
            b.build(self.root,b.DEFAULT_BASE,self.review_file,digest)

    def test_rehashed_unreviewed_archive_refused(self):
        raw,review,digest=self.inspect()
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            payload={n:z.read(n) for n in z.namelist() if n!=b.MANIFEST}
        payload["amadeus/web_live_proactive.py"]+=b"\n# unreviewed synthetic change\n"
        manifest=b._manifest(payload)
        changed=b.base._archive({**payload,b.MANIFEST:b.base._canonical(manifest)})
        # Even with a fresh externally pinned archive+manifest digest in the
        # review, the patch delta must be precisely the declared changed list.
        forged={**review,"archive_sha256":b.base._sha(changed),"archive_bytes":len(changed),"manifest":manifest}
        self.review_file.write_bytes(b.base._canonical(forged))
        dst=self.root/b.BUNDLE;dst.write_bytes(changed)
        with self.assertRaisesRegex(ValueError,"unreviewed_source_difference"):
            b.verify(dst,forged["archive_sha256"],base_zip=b.DEFAULT_BASE,review_path=self.review_file,
                     review_sha256=b.base._sha(b.base._canonical(forged)))


if __name__=="__main__":
    unittest.main()

