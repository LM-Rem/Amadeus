"""Deterministic code-only Web host candidate; fixtures are not personal data."""
import ast
import hashlib
import io
import os
from pathlib import Path
import stat
from tempfile import TemporaryDirectory
from unittest import TestCase
import zipfile

from tools import build_web_host_candidate as c


class WebHostCandidateTests(TestCase):
    def setUp(self):
        self.tmp = Path(self.enterContext(TemporaryDirectory()))
        self.source = self.tmp / "source"
        for path in c.MEMBERS:
            p = self.source / path
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(("# isolated synthetic fixture\n" + path + "\n").encode("utf-8"))
        self.first = self.tmp / "first.zip"
        self.second = self.tmp / "second.zip"

    def test_reproducible_across_checkout_line_endings_mtime_and_destination(self):
        one = c.build(self.first, repo=self.source)
        for path in c.MEMBERS:
            p = self.source / path
            p.write_bytes(p.read_bytes().replace(b"\n", b"\r\n"))
            os.utime(p, (1680000100, 1700000000))
        two = c.build(self.second, repo=self.source)
        self.assertEqual(self.first.read_bytes(), self.second.read_bytes())
        self.assertEqual(one["manifest"], two["manifest"])
        self.assertEqual(one["sha256"], hashlib.sha256(self.first.read_bytes()).hexdigest())
        sha = self.first.with_name(self.first.name + ".sha256")
        self.assertEqual(sha.read_text("ascii"), one["sha256"] + "  first.zip\n")
        self.assertEqual(c.check(self.first, sha256=one["sha256"].upper()), one)

    def test_no_real_file_paths_are_traversed_or_added_and_default_is_ignored_dir(self):
        for name in ("userdata/real.sqlite3", "server.key", "server.pem", ".env", "models/F1.bin",
                     "assets/live2d/model.moc3", "amadeus/extra.py", "clients/web/extra.js"):
            p = self.source / name
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text("synthetic marker that must not travel", encoding="utf8")
        out = c.build(repo=self.source)
        package = Path(out["zip"])
        self.assertEqual(package.relative_to(self.source).parts[:2], ("build", "web-host-candidate"))
        expected = sorted((*c.MEMBERS, c.MANIFEST))
        with zipfile.ZipFile(package, "r") as zip_file:
            self.assertEqual(zip_file.namelist(), expected)
            self.assertNotIn(b"synthetic marker that must not travel", package.read_bytes())
            for entry in zip_file.infolist():
                self.assertEqual(entry.create_system, 3)
                self.assertEqual(stat.S_IFMT(entry.external_attr >> 16), stat.S_IFREG)

    def test_required_absent_wrong_type_content_bounds_and_hardlink_are_refused(self):
        path = self.source / c.MEMBERS[0]
        original = path.read_bytes()
        path.unlink()
        with self.assertRaises(FileNotFoundError):
            c.build(self.first, repo=self.source)
        path.mkdir()
        with self.assertRaisesRegex(ValueError, "linked_or_invalid_candidate_file"):
            c.build(self.first, repo=self.source)
        path.rmdir()
        for body in (b"\x00", b"\xff"):
            path.write_bytes(body)
            with self.assertRaisesRegex(ValueError, "candidate_source"):
                c.build(self.first, repo=self.source)
        path.write_bytes(b"#" * (c.MAX_MEMBER + 1))
        with self.assertRaisesRegex(ValueError, "linked_or_invalid_candidate_file"):
            c.build(self.first, repo=self.source)
        path.unlink()
        elsewhere = self.tmp / "local-test-data.txt"
        elsewhere.write_bytes(original)
        os.link(elsewhere, path)
        with self.assertRaisesRegex(ValueError, "linked_or_invalid_candidate_file"):
            c.build(self.first, repo=self.source)
        self.assertTrue(elsewhere.exists())
        self.assertFalse(self.first.exists())

    def test_linked_source_file_and_linked_directory_are_refused(self):
        path = self.source / c.MEMBERS[0]
        target = self.tmp / "fixture.txt"
        target.write_bytes(path.read_bytes())
        path.unlink()
        try:
            path.symlink_to(target)
        except (OSError, NotImplementedError):
            self.skipTest("OS disallows unprivileged symlinks")
        with self.assertRaisesRegex(ValueError, "linked_or_invalid_candidate_file"):
            c.build(self.first, repo=self.source)
        link_to_tree = self.tmp / "checkout-link"
        link_to_tree.symlink_to(self.source, target_is_directory=True)
        with self.assertRaisesRegex(ValueError, "linked_or_invalid_directory"):
            c.build(self.second, repo=link_to_tree)
        self.assertFalse(self.second.exists())

    def test_no_overwrite_for_zip_checksum_or_extracted_directory(self):
        self.first.write_bytes(b"already exists")
        with self.assertRaises(FileExistsError):
            c.build(self.first, repo=self.source)
        self.assertEqual(self.first.read_bytes(), b"already exists")
        sha = self.second.with_name(self.second.name + ".sha256")
        sha.write_bytes(b"already exists")
        with self.assertRaises(FileExistsError):
            c.build(self.second, repo=self.source)
        self.assertFalse(self.second.exists())
        self.assertEqual(sha.read_bytes(), b"already exists")
        valid = self.tmp / "valid.zip"
        build = c.build(valid, repo=self.source)
        with self.assertRaises(FileExistsError):
            c.check(valid, extract=self.source, sha256=build["sha256"])
        target = self.tmp / "fresh"
        self.assertEqual(c.check(valid, extract=target)["extracted"], str(target))
        self.assertEqual(sorted(p.relative_to(target).as_posix() for p in target.rglob("*") if p.is_file()),
                         sorted((*c.MEMBERS, c.MANIFEST)))

    def test_preflight_checks_digest_manifest_file_list_kinds_and_exact_bytes(self):
        build = c.build(self.first, repo=self.source)
        checked = c.check(self.first)
        self.assertEqual(checked["sha256"], build["sha256"])
        target = self.tmp / "must-stay-absent"
        with self.assertRaisesRegex(ValueError, "candidate_digest_mismatch"):
            c.check(self.first, sha256="3" * 64, extract=target)
        self.assertFalse(target.exists())
        raw = self.first.read_bytes()
        with zipfile.ZipFile(io.BytesIO(raw), "r") as p:
            payload = {name: p.read(name) for name in p.namelist()}
        for label, zip_raw, expected in (
            ("extra", c._archive({**payload, "unlisted.txt": b"synthetic\n"}), "unexpected_candidate_members"),
            ("manifest", c._archive({**payload, c.MANIFEST: b"{}\n"}), "candidate_manifest_mismatch"),
            ("changed bytes", c._archive({**payload, c.MEMBERS[0]: b"# synthetic changed content\n"}),
             "candidate_manifest_mismatch"),
            ("trailing bytes", raw + b"synthetic tail", "noncanonical_candidate_zip"),
        ):
            with self.subTest(label=label):
                self.second.write_bytes(zip_raw)
                with self.assertRaisesRegex(ValueError, expected):
                    c.check(self.second, extract=target)
                self.assertFalse(target.exists())
        with io.BytesIO() as file:
            with zipfile.ZipFile(file, "w") as package:
                for name, data in sorted(payload.items()):
                    meta = zipfile.ZipInfo(name)
                    meta.create_system = 3
                    meta.external_attr = ((stat.S_IFLNK | 0o644) if name == c.MEMBERS[0] else c._MODE) << 16
                    package.writestr(meta, data)
            self.second.write_bytes(file.getvalue())
        with self.assertRaisesRegex(ValueError, "unsafe_candidate_member"):
            c.check(self.second, extract=target)
        self.assertFalse(target.exists())

    def test_repository_python_relative_imports_have_fixed_packaged_members(self):
        # Test the reviewed runtime graph independently of our fixture file contents.
        allowed = set(c.PYTHON)
        for module in c.PYTHON:
            source = c.REPO / "amadeus" / (module + ".py")
            tree = ast.parse(source.read_text(encoding="utf-8-sig"))
            for node in ast.walk(tree):
                if isinstance(node, ast.ImportFrom) and node.level == 1:
                    imports = {node.module} if node.module else {name.name for name in node.names}
                    self.assertFalse(imports - allowed, (module, imports - allowed))
