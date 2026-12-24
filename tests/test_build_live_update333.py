"""Synthetic #333 reviewed additions and single pinned entry replacement; no installed files or service operations."""
import io
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
import zipfile

from tools import build_live_update333 as b


@unittest.skipUnless(b.DEFAULT_BASE.is_file() and b.DEFAULT_BASE_REVIEW.is_file() and
                     b.prior.DEFAULT_BASE.is_file(),"frozen chain not present")
class ReviewedAdditions333(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.original=b._base_payload(b.DEFAULT_BASE)

    def setUp(self):
        self.t=Path(self.enterContext(TemporaryDirectory(prefix="amadeus-source-only333-"))).resolve()
        self.name="amadeus/web_component_release_install333.py"
        self.src=self.t/self.name;self.src.parent.mkdir()
        self.src.write_bytes(b'"""Synthetic metadata-only module; not real runtime."""\n')
        self.review=self.t/"review.json"

    def inspect(self):
        raw,review=b.assemble(self.t,b.DEFAULT_BASE,[self.name])
        return raw,review,b.base._sha(b.base._canonical(review))

    def test_deterministic_new_addition_and_independent_bootstrap(self):
        raw,review,digest=self.inspect()
        # Checkout source replacement cannot enter a #333 additions-only archive.
        (self.t/"amadeus"/"web_component_formal_dual.py").write_bytes(b"# unrelated scratch\n")
        self.assertEqual((raw,review,digest),self.inspect())
        self.assertFalse(review["deployment_ready"])
        b.freeze_review(self.t,b.DEFAULT_BASE,[self.name],self.review,digest)
        dst,expected=b.build(self.t,b.DEFAULT_BASE,self.review,digest)
        self.assertEqual(dst.read_bytes(),raw)
        slot=self.t/"isolated-slot"
        report=b.verify(dst,expected,base_zip=b.DEFAULT_BASE,review_path=self.review,review_sha256=digest,extract=slot)
        self.assertEqual(report["selected_additions"],1)
        self.assertFalse(report["deployment_ready"]);self.assertFalse(report["startup_granted"])
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            for n,v in self.original.items():self.assertEqual(z.read(n),v,n)
            self.assertEqual(z.read(self.name),self.src.read_bytes())
        from tools.component_control_boot282 import verify
        self.assertEqual(verify(slot,dst,expected)["release_sha256"],expected)

    def test_only_exact_pinned_entry_can_replace(self):
        name="amadeus/web_component_operator_entry.py"
        path=self.t/name
        path.write_bytes(self.original[name]+b"\n# synthetic approved lease entry edit\n")
        selected=sorted((self.name,name))
        raw,review=b.assemble(self.t,b.DEFAULT_BASE,selected)
        row=next(x for x in review["changes"] if x["path"]==name)
        self.assertEqual(row["before_sha256"],b.REPLACEMENTS[name])
        self.assertEqual(row["after_sha256"],b.base._sha(path.read_bytes()))
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            self.assertEqual(z.read(name),path.read_bytes())
            for n,v in self.original.items():
                if n!=name:self.assertEqual(z.read(n),v,n)
        digest=b.base._sha(b.base._canonical(review))
        self.review.write_bytes(b.base._canonical(review))
        dst=self.t/b.BUNDLE;dst.write_bytes(raw)
        report=b.verify(dst,review["archive_sha256"],base_zip=b.DEFAULT_BASE,review_path=self.review,
                        review_sha256=digest)
        self.assertEqual(report["selected_replacements"],1)
        self.assertEqual(report["selected_additions"],1)
        path.write_bytes(self.original[name])
        with self.assertRaisesRegex(ValueError,"reviewed_replacement_original_or_delta_mismatch"):
            b.assemble(self.t,b.DEFAULT_BASE,selected)
    def test_pin_previous_archive_and_review(self):
        bad=self.t/"modified-base.zip";bad.write_bytes(b.DEFAULT_BASE.read_bytes()+b"extra")
        with self.assertRaisesRegex(ValueError,"external_digest_mismatch"):
            b.assemble(self.t,bad,[self.name])
        review=self.t/"bad-prior-review.json";review.write_bytes(b.DEFAULT_BASE_REVIEW.read_bytes()+b" ")
        with self.assertRaisesRegex(ValueError,"external_review_digest_mismatch"):
            b.assemble(self.t,b.DEFAULT_BASE,[self.name],base_review=review)

    def test_unreviewable_and_changed_sources(self):
        with self.assertRaisesRegex(ValueError,"unreviewable_patch_member"):
            b.assemble(self.t,b.DEFAULT_BASE,["amadeus/web_component_formal_dual.py"])
        with self.assertRaisesRegex(ValueError,"duplicate_patch_member"):
            b.assemble(self.t,b.DEFAULT_BASE,[self.name,self.name])
        raw,review,digest=self.inspect()
        with self.assertRaisesRegex(ValueError,"external_review_digest_mismatch"):
            b.freeze_review(self.t,b.DEFAULT_BASE,[self.name],self.review,"0"*64)
        b.freeze_review(self.t,b.DEFAULT_BASE,[self.name],self.review,digest)
        self.src.write_bytes(self.src.read_bytes()+b"# changed after review\n")
        with self.assertRaisesRegex(ValueError,"reviewed_sources_differ"):
            b.build(self.t,b.DEFAULT_BASE,self.review,digest)

    def test_rehashed_unreviewed_replacement_refused(self):
        raw,review,digest=self.inspect()
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            payload={n:z.read(n) for n in z.namelist() if n!=b.MANIFEST}
        payload["amadeus/web_component_formal_dual.py"]+=b"\n# unreviewed synthetic alteration\n"
        manifest=b._manifest(payload)
        bad=b.base._archive({**payload,b.MANIFEST:b.base._canonical(manifest)})
        forged={**review,"manifest":manifest,"archive_sha256":b.base._sha(bad),"archive_bytes":len(bad)}
        self.review.write_bytes(b.base._canonical(forged))
        dst=self.t/b.BUNDLE;dst.write_bytes(bad)
        with self.assertRaisesRegex(ValueError,"base332_member_replaced"):
            b.verify(dst,forged["archive_sha256"],base_zip=b.DEFAULT_BASE,review_path=self.review,
                     review_sha256=b.base._sha(b.base._canonical(forged)))


if __name__=="__main__":unittest.main()

