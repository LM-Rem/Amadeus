"""Detached old/new synthetic source slots; no real directory, identity or service."""
from contextlib import redirect_stdout
from copy import deepcopy
from io import StringIO
import json
import os
from pathlib import Path
import shutil
from unittest import TestCase, mock
from uuid import uuid4
import zipfile

from amadeus import web_component_release_install333 as review
from tools import component_release_boot333 as boot
from tools import component_release_prepare334 as tool
from tests import test_web_component_release_install333 as fixture


class Prepare334(TestCase):
    def put(self, file, obj):
        file.write_bytes(boot.canonical(obj))
        return file

    def slot(self, kind, number):
        d = self.detached/(kind+"-slot")
        d.mkdir()
        names = {
            "amadeus/__init__.py": ("# "+kind+" synthetic source\n").encode("ascii"),
            "tools/"+(boot.OLD_LAUNCHER if kind == "old" else boot.LAUNCHER):
                ("# "+kind+" synthetic archived launcher\n").encode("ascii"),
        }
        rows = [{"path": name, "bytes": len(data), "sha256": boot.h(data)}
                for name, data in sorted(names.items())]
        mark = f"MANIFEST{number}.json"
        names[mark] = boot.canonical({
            "format": f"amadeus-product-{number}-v1",
            "mode": "offline-source-slot-not-deployed", "files": rows,
            "content_sha256": boot.h(boot.canonical(rows)),
        })
        archive = self.detached/(kind+"-archive.zip")
        with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_STORED) as z:
            for name, data in sorted(names.items()):
                dest = d/name
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(data)
                z.writestr(name, data)
        digest = boot.h(archive.read_bytes())
        return digest, boot.verify(d, archive, digest)

    def setUp(self):
        fixture.InstallReview333.setUp(self)
        self.platform = "windows" if os.name == "nt" else "linux"
        self.detached = self.t/"detached"; self.detached.mkdir()
        self.old_root = self.t/"old-protected"
        self.new_root = self.t/"future-protected"
        self.enterContext(mock.patch.dict(tool.ROOTS, {self.platform: str(self.new_root)}))
        self.enterContext(mock.patch.dict(tool.OLD_ROOTS, {self.platform: str(self.old_root)}))
        self.put(self.detached/tool.MARKER, {"format": tool.INPUT_FORMAT, "detached_only": True})
        old_sha, self.old_att = self.slot("old", 321)
        new_sha, self.new_att = self.slot("new", 333)
        self.config["release"] = {"artifact": str(self.old_root/"old-archive.zip"), "sha256": old_sha}
        # Real historical standalone launcher is separately pinned, not
        # necessarily identical to the archived source.
        (self.detached/"old-bootstrap.py").write_bytes(b"# independent pinned fixture bootstrap\n")
        self.put(self.detached/"old-config.json", self.config)
        self.put(self.detached/"old-setup.json", self.setup)
        self.old_pin = {"format": "amadeus-operator-install-282-v1",
                        "slot": str(self.old_root/"slot"),
                        "archive": self.config["release"]["artifact"],
                        "release_sha256": old_sha,
                        "operator_config": str(self.old_root/"config.json"),
                        "config_sha256": boot.h((self.detached/"old-config.json").read_bytes()),
                        "installation": str(self.old_root/"setup.json"),
                        "installation_sha256": boot.h((self.detached/"old-setup.json").read_bytes()),
                        "root_pin": "d"*64,
                        "bootstrap_sha256": boot.h((self.detached/"old-bootstrap.py").read_bytes())}
        self.pin_path = self.put(self.detached/"old-pin.json", self.old_pin)
        for dest, source in (("cold-review.json", self.review_path),
                             ("selection.json", Path(self.config["selection"]["manifest"])),
                             ("conversion.json", Path(self.config["activation"]["peer_readiness"]))):
            shutil.copyfile(source, self.detached/dest)
        self.args = {"old_pin_sha256": boot.h(self.pin_path.read_bytes()),
                     "cold_review_sha256": boot.h((self.detached/"cold-review.json").read_bytes()),
                     "new_release_sha256": new_sha, "request": str(uuid4())}
        self.original = {str(p.relative_to(self.detached)): boot.h(p.read_bytes())
                         for p in self.detached.rglob("*") if p.is_file()}

    def generate(self, **overrides):
        return tool.plan(self.detached, **{**self.args, **overrides})

    def unchanged(self):
        self.assertEqual(self.original, {str(p.relative_to(self.detached)): boot.h(p.read_bytes())
                         for p in self.detached.rglob("*") if p.is_file()})

    def test_deterministic_plan_and_actual_synthetic_selector_comparison(self):
        plan = self.generate()
        self.assertEqual(plan, self.generate())
        self.assertFalse(self.new_root.exists())
        self.assertFalse(self.old_root.exists())
        self.assertFalse(plan["startup_allowed"])
        self.assertFalse(plan["actual_protected_installation_verified"])
        docs = plan["documents"]
        next_config = docs["config"]["document"]
        undone = deepcopy(next_config)
        undone["release"] = self.config["release"]
        undone["activation"]["record"] = self.config["activation"]["record"]
        self.assertEqual(undone, self.config)
        next_setup = docs["setup"]["document"]
        self.assertEqual({**next_setup, "enrollment": self.setup["enrollment"]}, self.setup)
        self.assertEqual(plan["comparison"], review.review_install_pair(
            self.old_pin, docs["pin"]["document"],
            (self.detached/"old-config.json").read_bytes(), boot.canonical(next_config),
            (self.detached/"old-setup.json").read_bytes(), boot.canonical(next_setup),
            self.old_att, self.new_att, self.review))
        # Materialize the plan in the isolated fictional control roots only.
        # ACL checks are stubbed; ALL content/slot/config/selection/metadata
        # digest and actual selector inspect comparisons are real.
        self.old_root.mkdir()
        shutil.copytree(self.detached/"old-slot", self.old_root/"slot")
        for src, dest in (("old-archive.zip", "old-archive.zip"),
                          ("old-bootstrap.py", boot.OLD_LAUNCHER),
                          ("old-config.json", "config.json"), ("old-setup.json", "setup.json"),
                          ("old-pin.json", boot.FILE)):
            shutil.copyfile(self.detached/src, self.old_root/dest)
        stage = plan["stages"]["prepare"]
        for folder in stage["new_directories"]:
            Path(folder).mkdir()
        for f in stage["new_files"]:
            kind, location = f["source"].split(":", 1)
            raw = ((self.detached/location).read_bytes() if kind == "detached"
                   else boot.canonical(docs[location.split(".")[-1]]["document"]))
            self.assertEqual((boot.h(raw), len(raw)), (f["sha256"], f["bytes"]))
            target = Path(f["target"])
            with target.open("xb") as stream:
                stream.write(raw)
        self.assertFalse((self.new_root/tool.ENROLLMENT).exists())
        self.assertFalse((self.new_root/tool.GRANT).exists())
        self.assertEqual(len({row["target"] for row in stage["new_files"]}), len(stage["new_files"]))
        with mock.patch.object(boot, "admin_batch", side_effect=lambda paths:list(paths)):
            selector, inputs, actual_review = boot._inputs(
                self.new_root, self.old_root, self.new_root/boot.LAUNCHER)
            actual = boot._compare(selector, inputs, actual_review, review.review_install_pair)
            inspected = boot._invoke(self.new_root, selector, inputs, actual_review,
                                     "inspect", None, review.review_install_pair, mock.Mock())
        self.assertEqual(actual, plan["comparison"])
        self.assertEqual(inspected["comparison"], plan["comparison"])
        self.assertFalse(inspected["startup_allowed"])
        # Even if the configured original lineage paths disappear, planning
        # still only uses detached evidence copies and produces same bytes.
        Path(self.config["selection"]["manifest"]).unlink()
        Path(self.config["activation"]["peer_readiness"]).unlink()
        self.review_path.unlink()
        self.assertEqual(plan, self.generate())
        self.unchanged()

    def test_cli_new_file_only_no_overwrite_or_install(self):
        out = self.t/"prepare334.json"
        argv = ["--detached-directory", str(self.detached), "--out-new", str(out)]
        for key, value in self.args.items():
            argv += ["--"+key.replace("_","-"), value]
        with redirect_stdout(StringIO()) as buf:
            self.assertEqual(tool.main(argv), 0)
        response = json.loads(buf.getvalue())
        raw = out.read_bytes()
        self.assertEqual(response["sha256"], boot.h(raw))
        self.assertEqual(raw, boot.canonical(self.generate()))
        with redirect_stdout(StringIO()):
            self.assertEqual(tool.main(argv), 1)
        self.assertEqual(out.read_bytes(), raw)
        self.assertFalse(self.new_root.exists())
        self.assertFalse(self.old_root.exists())
        self.unchanged()

    def test_mismatched_review_pins_and_archive_contents_refused(self):
        for key in ("old_pin_sha256", "cold_review_sha256", "new_release_sha256"):
            with self.subTest(key=key), self.assertRaises(ValueError):
                self.generate(**{key: "0"*64})
        old_config = self.detached/"old-config.json"
        original = old_config.read_bytes()
        old_config.write_bytes(original+b"\n")
        with self.assertRaisesRegex(ValueError, "old_pinned_bytes"):
            self.generate()
        old_config.write_bytes(original)
        p = self.detached/"new-slot"/"amadeus"/"__init__.py"
        p.write_bytes(b"# modified after extraction\n")
        with self.assertRaises(ValueError):
            self.generate()
        self.assertFalse(self.new_root.exists())

    def test_validly_rehashed_old_documents_cannot_point_inside_new_root(self):
        original = deepcopy(self.config)
        original["activation"]["record"] = str(self.new_root/"existing-grant.json")
        raw = boot.canonical(original)
        (self.detached/"old-config.json").write_bytes(raw)
        self.old_pin["config_sha256"] = boot.h(raw)
        self.put(self.pin_path, self.old_pin)
        digest = boot.h(self.pin_path.read_bytes())
        with self.assertRaisesRegex(ValueError, "new_root_overlaps_existing"):
            self.generate(old_pin_sha256=digest)
        self.assertFalse(self.new_root.exists())

    def test_fixed_roots_rejected_before_resolve_or_read(self):
        with mock.patch.object(Path, "resolve", side_effect=AssertionError("must not resolve")):
            for p in (self.new_root, self.old_root, self.new_root/"anything", self.new_root.parent):
                with self.subTest(p=p), self.assertRaisesRegex(ValueError, "detached_only"):
                    tool._safe_review_path(p, directory=True)

    def test_detached_exact_allowlist_and_late_lineage_drift(self):
        extra = self.detached/"unapproved.txt"
        extra.write_bytes(b"not part of public review")
        with self.assertRaisesRegex(ValueError, "detached_exact_files_required"):
            self.generate()
        extra.unlink()
        selection = self.detached/"selection.json"
        selection.write_bytes(b'{"different":"synthetic evidence"}')
        with self.assertRaisesRegex(ValueError, "prepared_review_binding"):
            self.generate()
        self.assertFalse(self.new_root.exists())
