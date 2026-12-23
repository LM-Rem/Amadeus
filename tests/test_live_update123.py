"""Reproducible and fail-closed archive handling; only synthetic source trees and temporary outputs."""
import io
from pathlib import Path
import tempfile
import unittest
import zipfile

from tools import build_live_update123 as pack


class Candidate123(unittest.TestCase):
    def setUp(self):
        self.tmp=Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.root=self.tmp/"src"
        for n,s in pack.SOURCES.items():
            path=self.root/s;path.parent.mkdir(parents=True,exist_ok=True)
            path.write_bytes(b"first-party fixture\r\n")
        self.review=self.tmp/"review.json"
        self.out=self.tmp/"out"/pack.BUNDLE

    def ready(self):
        pack.freeze_review(self.root,self.review)
        return pack.build(self.root,self.review,self.out)

    def test_reproducible_lf_crlf_and_outside_files_ignored(self):
        first,digest=self.ready()
        original=first.read_bytes()
        p=self.root/"assets"/"private-note.txt";p.parent.mkdir();p.write_text("synthetic private sentinel")
        (self.root/"amadeus/web_daily_live.py").write_bytes(b"first-party fixture\n")
        second,digest2=pack.build(self.root,self.review,self.out)
        self.assertEqual((original,digest),(second.read_bytes(),digest2))
        self.assertNotIn(b"synthetic private sentinel",original)
        target=self.tmp/"isolated"
        result=pack.verify(first,digest,extract=target)
        self.assertEqual(result["payload_files"],len(pack.MEMBERS))
        self.assertSetEqual({str(f.relative_to(target).as_posix()) for f in target.rglob("*") if f.is_file()},
                            {*pack.MEMBERS,pack.MANIFEST})
        self.assertEqual((target/"amadeus/web_daily_live.py").read_bytes(),b"first-party fixture\n")
        self.assertFalse((target/"assets").exists())

    def test_changed_source_review_and_previous_output_never_overwritten(self):
        first,_=self.ready();old=first.read_bytes();oldreview=self.review.read_bytes()
        (self.root/"amadeus/web.py").write_text("next revision\n")
        with self.assertRaisesRegex(ValueError,"reviewed_sources_differ"): pack.build(self.root,self.review,self.out)
        with self.assertRaisesRegex(ValueError,"existing_review_differs"): pack.freeze_review(self.root,self.review)
        self.assertEqual(old,first.read_bytes());self.assertEqual(oldreview,self.review.read_bytes())

    def test_refuses_wrong_independent_digest_and_existing_output_target(self):
        z,d=self.ready();dest=self.tmp/"would-be-new-slot"
        with self.assertRaisesRegex(ValueError,"external_digest_mismatch"): pack.verify(z,"0"*64,extract=dest)
        self.assertFalse(dest.exists())
        dest.mkdir();(dest/"receipt").write_text("old")
        with self.assertRaises(FileExistsError): pack.verify(z,d,extract=dest)
        self.assertEqual((dest/"receipt").read_text(),"old")

    def test_inner_record_and_unlisted_member_refused_even_with_matching_outer(self):
        z,_=self.ready()
        with zipfile.ZipFile(z) as archive: original={n:archive.read(n) for n in archive.namelist()}
        for change,error in (({"amadeus/web_daily_live.py":b"changed\n"},"member_digest_or_manifest_mismatch"),
                             ({"extra-note.txt":b"other\n"},"unexpected_archive_members")):
            with self.subTest(error=error):
                raw=pack.base._archive({**original,**change}); bogus=self.tmp/"repacked.zip";bogus.write_bytes(raw)
                with self.assertRaisesRegex(ValueError,error): pack.verify(bogus,pack.base._sha(raw))

    def test_rejects_noncanonical_tail_and_output_or_sidecar_drift(self):
        z,d=self.ready();raw=z.read_bytes()+b"extra";new=self.tmp/"with-tail.zip";new.write_bytes(raw)
        with self.assertRaisesRegex(ValueError,"noncanonical_archive"): pack.verify(new,pack.base._sha(raw))
        z.with_name(z.name+".sha256").write_bytes(b"not the reviewed sidecar")
        with self.assertRaisesRegex(ValueError,"unexpected_existing_artifact"):
            pack.build(self.root,self.review,self.out)

    def test_detects_obvious_key_literals_and_disallows_any_other_placeholder(self):
        prev=self.root/"amadeus/web_live_preview.py"
        prev.write_bytes(b'example = "'+pack._SYNTH+b'"\n')
        pack.assemble(self.root)
        for name,value in (("amadeus/web.py",pack._SYNTH),
                           ("amadeus/web_live_preview.py",pack._SYNTH+b"unexpected"),
                           ("amadeus/web.py",b"-----BEGIN PRIVATE KEY-----")):
            with self.subTest(name=name), self.assertRaisesRegex(ValueError,"source_content_refused"):
                (self.root/name).write_bytes(value)
                try:pack.assemble(self.root)
                finally:(self.root/name).write_bytes(b"first-party fixture\n")

    def test_source_member_removed_or_redirected_refused(self):
        path=self.root/"amadeus/web.py";path.unlink()
        with self.assertRaises(FileNotFoundError): pack.assemble(self.root)
        outside=self.tmp/"unrelated-purely-synthetic.py"; outside.write_text("unrelated")
        try: path.hardlink_to(outside)
        except OSError: self.skipTest("workspace does not support hard links")
        with self.assertRaisesRegex(ValueError,"linked_or_invalid_candidate_file"): pack.assemble(self.root)

