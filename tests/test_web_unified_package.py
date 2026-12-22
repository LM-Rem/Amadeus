"""Reproducible, literal source-only ZIP and fail-before-extract integrity checks."""
from pathlib import Path
import tempfile
import unittest
import zipfile

from tools import build_web_unified as pkg


class UnifiedPackageTests(unittest.TestCase):
    def test_two_builds_identical_and_extract_exact_sources_only(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            first = pkg.build(root / "one.zip")
            second = pkg.build(root / "two.zip")
            self.assertEqual(first["sha256"], second["sha256"])
            self.assertEqual((root / "one.zip").read_bytes(), (root / "two.zip").read_bytes())
            with self.assertRaises(FileExistsError):
                pkg.build(root / "one.zip")
            pkg.check(root / "one.zip", expected=first["sha256"], extract=root / "clean")
            got = {p.relative_to(root / "clean").as_posix() for p in (root / "clean").rglob("*") if p.is_file()}
            self.assertEqual(got, set(pkg.MEMBERS) | {pkg.MANIFEST})
            for name in pkg.MEMBERS:
                self.assertIn(Path(name).suffix, {".py", ".html", ".css", ".js"})
                self.assertTrue(name.startswith(("amadeus/", "clients/web/")))
            with self.assertRaises(FileExistsError):
                pkg.check(root / "one.zip", expected=first["sha256"], extract=root / "clean")

    def test_changed_or_mismatched_zip_not_extracted(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            path = root / "source.zip"
            pkg.build(path)
            with self.assertRaisesRegex(ValueError, "^unified_digest_mismatch$"):
                pkg.check(path, expected="0"*64, extract=root/"not-created")
            altered = path.read_bytes() + b"surplus"
            (root/"altered.zip").write_bytes(altered)
            with self.assertRaisesRegex(ValueError, "^noncanonical_unified_zip$"):
                pkg.check(root/"altered.zip", expected=pkg.base._sha(altered), extract=root/"not-created")
            self.assertFalse((root/"not-created").exists())

    def test_only_expected_members_and_source_dependencies(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            wrong = root / "extra.zip"
            with zipfile.ZipFile(wrong, "w") as z:
                z.writestr("runtime/settings.example.json", "{}")
            with self.assertRaisesRegex(ValueError, "^unexpected_unified_files$"):
                pkg.check(wrong, expected=pkg.base._sha(wrong.read_bytes()), extract=root/"not-created")
            self.assertFalse((root/"not-created").exists())
        with self.assertRaisesRegex(ValueError, "missing_explicit_source_dependency"):
            pkg._verify_source({"amadeus/web_unified.py": b"from .arbitrary_module import example\n"})

        with self.assertRaisesRegex(ValueError, "possible_embedded_secret"):
            pkg._verify_source({"clients/web/app.js": b"/*-----BEGIN PRIVATE KEY-----*/"})

    def test_verifier_kit_deterministic_and_contains_only_tester_and_verified_release(self):
        from tools import build_web_unified_acceptance as kit
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            inner = root / "runtime.zip"
            sha = pkg.build(inner)["sha256"]
            with self.assertRaisesRegex(ValueError, "unified_digest_mismatch"):
                kit.build(inner, "e"*64, root / "blocked.zip")
            self.assertFalse((root/"blocked.zip").exists())
            a = kit.build(inner, sha, root/"a.zip")
            b = kit.build(inner, sha, root/"b.zip")
            self.assertEqual(a["sha256"], b["sha256"])
            with zipfile.ZipFile(a["zip"]) as z:
                self.assertEqual(z.read(pkg.BUNDLE), inner.read_bytes())
                self.assertIn(sha.encode(), z.read("__main__.py"))
                self.assertTrue(all(n == pkg.BUNDLE or n.endswith(".py") for n in z.namelist()))
                self.assertEqual(len(z.namelist()), 10)
