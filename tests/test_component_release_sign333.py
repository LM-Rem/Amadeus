"""User signing ceremony with disposable identities, cold snapshots and mTLS."""
from contextlib import redirect_stdout
from copy import deepcopy
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, mock
import json
import os

from amadeus import web_component_formal_activation as a
from amadeus import web_component_formal_dual as f
from amadeus import web_component_formal_release_transition332 as r
from tools import component_owner_identity280 as ids
from tools import component_personal_recovery315 as recovery
from tools import component_tls_workflow304 as tls
from tools import component_release_sign333 as cli
from tests import test_web_component_formal_release_transition332 as s
from tests import test_web_component_formal_dual280 as fx
from tests import test_web_component_formal_renewal320 as oldfx


class ReleaseSign333(TestCase):
    base_fixture = s.ReleaseTransition332
    setUpClass = classmethod(fx.FormalDual280.setUpClass.__func__)
    setUp = oldfx.Renewal320.setUp
    sign = fx.FormalDual280.sign
    fence = fx.FormalDual280.fence
    boot = fx.FormalDual280.boot
    serve = fx.FormalDual280.serve
    signer = oldfx.Renewal320.signer
    stopped = oldfx.Renewal320.stopped
    sync = oldfx.Renewal320.sync
    sign_profile = oldfx.Renewal320.sign_profile
    cold = s.ReleaseTransition332.cold
    setup_cold = s.ReleaseTransition332.setup_cold
    old_release = s.ReleaseTransition332.old_release
    new_release = s.ReleaseTransition332.new_release
    cfg = s.ReleaseTransition332.cfg
    ev = s.ReleaseTransition332.ev

    def fixture(self, new_native=False):
        self.setup_cold(new_native=new_native)
        home = Path.home().resolve() if os.name == "nt" else None
        root = Path(self.enterContext(TemporaryDirectory(prefix="amadeus333-sign-", dir=home))).resolve()
        self.control = root/"recovery"
        self.control.mkdir(mode=0o700)
        docs = {}
        for role in ("root", "owner"):
            target = self.control/role
            target.mkdir(mode=0o700)
            for name in ("public.json", "private.pk8"):
                # Only copy the temporary #280 identities from this fixture.
                ids._write_new(target/name, (self.base/role/name).read_bytes())
            docs[role] = ids.identity(target/"public.json", role)
        recovery._save(self.control/recovery.MARK, recovery._receipt(self.control, docs))
        self.evidence = root/"evidence"
        self.evidence.mkdir(mode=0o700)
        self.reviewed = {
            "format": cli.REVIEW_FORMAT, "request": self.request,
            "releases": {"old": self.old_release, "new": self.new_release},
            "nodes": {n: {
                "old_config_sha256": self.g["config_sha256"][n],
                "new_config_sha256": self.cfg[n],
                "old_evidence_sha256": self.g["evidence_sha256"][n],
                "new_evidence_sha256": self.ev[n],
                "old_pin_sha256": fx.digest("old protected pin "+n),
                "new_pin_sha256": fx.digest("new protected pin "+n),
            } for n in r.NODES},
        }
        self.inputs = {
            "root_public": self.control/"root"/"public.json",
            "root_pin": self.anchor.pinned_sha256,
            "old_enrollment": self.evidence/"old-enrollment.json",
            "old_boot_grant": self.evidence/"old-grant.json",
            "pc_receipt": self.evidence/"pc-receipt.json",
            "cloud_receipt": self.evidence/"cloud-receipt.json",
            "request": self.request, "approval": fx.uid(),
            "reviewed_evidence": self.evidence/"review.json",
            "reviewed_evidence_sha256": tls.sha(tls.json_raw(self.reviewed)),
            "crypto": self.crypto,
        }
        for name, obj in (("old_enrollment", self.profile.enrollment),
                          ("old_boot_grant", self.profile.boot_grant),
                          ("pc_receipt", self.receipts["pc"]),
                          ("cloud_receipt", self.receipts["cloud"]),
                          ("reviewed_evidence", self.reviewed)):
            ids._write_new(self.inputs[name], tls.json_raw(obj))
        self.out = self.evidence/"public-signed-bundle.json"
        self.events = []
        self.digests = []
        self.prompts = []
        self.original_inputs = {k: p.read_bytes() for k, p in self.inputs.items()
                                if isinstance(p, Path)}

    def confirm(self, digest):
        self.digests.append(digest)
        return digest

    def ask(self):
        self.prompts.append(1)
        return self.secret

    def workflow(self, **overrides):
        args = {**self.inputs, "recovery_control": self.control, "out_new": self.out,
                "confirm": self.confirm, "ask": self.ask, "announce": self.events.append}
        return cli.sign_release(**{**args, **overrides})

    def read_valid(self):
        bundle = ids._read(self.out)
        self.assertEqual(self.out.read_bytes(), tls.json_raw(bundle))
        new = cli.validate_bundle(self.profile, self.receipts, self.request,
                                  self.inputs["reviewed_evidence_sha256"], bundle)
        return bundle, new

    def check_preservation(self):
        for key, raw in self.original_inputs.items():
            self.assertEqual(self.inputs[key].read_bytes(), raw)
        for node in r.NODES:
            self.assertEqual(oldfx.native_hashes(self.files[node]), self.before[node])

    def test_exact_old_enrollment_owner_grant_and_two_distinct_approvals(self):
        self.fixture()
        preview = cli.inspect(**self.inputs)
        self.assertFalse(preview["root_signature_required"])
        self.assertIsNotNone(preview["boot_grant_review"])
        self.assertFalse(self.out.exists())
        with mock.patch.object(recovery, "open_control", wraps=recovery.open_control) as unlock:
            result = self.workflow()
        self.assertEqual([x.kwargs["roles"] for x in unlock.call_args_list], [("owner",)])
        self.assertEqual(len(self.prompts), 1)
        self.assertEqual(len(self.digests), 4)  # manifest, grant, transition, selector
        self.assertEqual(len(set(self.digests)), 4)
        self.assertEqual(self.digests[1], preview["boot_grant_review"]["confirm_sha256"])
        self.assertFalse(result["root_signature_created"])
        self.assertFalse(result["starts_service"])
        self.assertEqual(result["sha256"], tls.sha(self.out.read_bytes()))
        bundle, new = self.read_valid()
        self.assertEqual(bundle["enrollment"], self.profile.enrollment)
        self.assertNotEqual(new.boot_grant, self.profile.boot_grant)
        self.assertEqual(bundle["selector_approval"]["payload"]["nodes"],
                         {n: {k: self.reviewed["nodes"][n][k]
                              for k in ("old_pin_sha256", "new_pin_sha256")} for n in r.NODES})
        self.assertEqual(bundle["selector_approval"]["payload"]["generation"], 1)
        self.assertFalse(bundle["selector_approval"]["payload"]["external_channels_authorized"])
        # Exact new selector signature cannot be relabeled as #332 transition.
        wrong = {"payload": bundle["release_transition"]["payload"],
                 "signature": bundle["selector_approval"]["signature"]}
        with self.assertRaises(ValueError):
            r.authorized(self.profile, new, self.receipts, self.request, wrong)
        changed = deepcopy(bundle)
        changed["reviewed_evidence"]["nodes"]["pc"]["new_pin_sha256"] = fx.digest("wrong pin")
        changed["reviewed_evidence_sha256"] = tls.sha(tls.json_raw(changed["reviewed_evidence"]))
        with self.assertRaisesRegex(ValueError, "selector_binding"):
            cli.validate_bundle(self.profile, self.receipts, self.request,
                                changed["reviewed_evidence_sha256"], changed)
        self.assertNotIn(self.secret, self.out.read_text("ascii"))
        self.assertNotIn(self.secret, str(self.events))
        # Exercise the metadata-only historical helper without changing live
        # runtime rules. The host independently authenticates applied receipts;
        # here the simulated completion instant validates metadata signatures.
        at = f._now()
        historical_args = (self.profile, new, self.receipts, self.request,
                           bundle["release_transition"], self.reviewed,
                           self.inputs["reviewed_evidence_sha256"], bundle["selector_approval"])
        until = bundle["selector_approval"]["payload"]["until_ms"]
        with mock.patch.object(f, "_now", return_value=until+1):
            with self.assertRaises(ValueError):
                cli.verify_selector_approval(*historical_args)
            history = cli.verify_selector_approval_at(*historical_args, applied_ms=at)
            self.assertTrue(history["historical_only"])
            self.assertFalse(history["current_authorization"])
            self.assertEqual(history["selector"], bundle["selector_approval"]["payload"])
            with self.assertRaises(ValueError):
                cli.verify_selector_approval_at(*historical_args, applied_ms=until)
            with self.assertRaisesRegex(ValueError, "historical_future"):
                cli.verify_selector_approval_at(*historical_args, applied_ms=until+2)
        self.check_preservation()

    def test_changed_initial_requires_separate_root_and_owner_review_one_phrase(self):
        self.fixture(new_native=True)
        preview = cli.inspect(**self.inputs)
        self.assertTrue(preview["root_signature_required"])
        self.assertIsNone(preview["boot_grant_review"])
        with mock.patch.object(recovery, "open_control", wraps=recovery.open_control) as unlock:
            result = self.workflow()
        self.assertEqual([x.kwargs["roles"] for x in unlock.call_args_list], [("root",), ("owner",)])
        self.assertTrue(result["root_signature_created"])
        self.assertEqual(len(self.prompts), 1)
        self.assertEqual(len(self.digests), 5)
        self.assertEqual(len(set(self.digests)), 5)
        self.assertEqual(self.digests[1], preview["root_review"]["confirm_sha256"])
        _, new = self.read_valid()
        e, g, _ = new.validate()
        oe, og, _ = self.profile.validate()
        self.assertEqual({k: v for k, v in e.items() if k != "initial"},
                         {k: v for k, v in oe.items() if k != "initial"})
        self.assertEqual(e["initial"], {n: self.receipts[n]["payload"]["native"] for n in r.NODES})
        allowed = {"enrollment", "approval", "config_sha256", "evidence_sha256"}
        self.assertEqual({k: v for k, v in g.items() if k not in allowed},
                         {k: v for k, v in og.items() if k not in allowed})
        self.check_preservation()

    def test_decline_selector_leaves_no_signed_bundle_no_overwrite(self):
        self.fixture()
        def refuse_last(digest):
            self.digests.append(digest)
            return "" if len(self.digests) == 4 else digest
        with self.assertRaisesRegex(ValueError, "exact_review"):
            self.workflow(confirm=refuse_last)
        self.assertEqual(len(self.prompts), 1)
        self.assertFalse(self.out.exists())
        self.check_preservation()
        # Existing output and declined first review do not prompt a phrase.
        ids._write_new(self.out, b"prior synthetic result")
        with self.assertRaises(ValueError):
            self.workflow(ask=lambda: self.fail("unlock after existing output"))
        self.assertEqual(self.out.read_bytes(), b"prior synthetic result")
        self.out.unlink()
        with self.assertRaisesRegex(ValueError, "exact_review"):
            self.workflow(confirm=lambda _: "", ask=lambda: self.fail("unlock before review"))
        self.assertFalse(self.out.exists())

    def test_bad_receipt_bad_manifest_and_review_time_change_fail_before_unlock(self):
        self.fixture()
        bad = deepcopy(self.reviewed)
        bad["nodes"]["pc"]["new_config_sha256"] = fx.digest("different config")
        p = self.evidence/"bad.json"
        ids._write_new(p, tls.json_raw(bad))
        with self.assertRaisesRegex(ValueError, "review_binding"):
            self.workflow(reviewed_evidence=p, reviewed_evidence_sha256=tls.sha(p.read_bytes()),
                          ask=lambda: self.fail("unexpected unlock"))
        bad_receipt = deepcopy(self.receipts["cloud"])
        bad_receipt["payload"]["observed_ms"] -= r.MAX_AGE+1
        bad_receipt["signature"] = self.signer("cloud")(r._signature_input("cloud", bad_receipt["payload"]))
        p = self.evidence/"stale.json"
        ids._write_new(p, tls.json_raw(bad_receipt))
        with self.assertRaisesRegex(ValueError, "receipt_expired"):
            self.workflow(cloud_receipt=p, ask=lambda: self.fail("unexpected unlock"))
        def modify_before_signature(digest):
            # Any change to the pre-reviewed input after operator review is
            # rejected before unlocking even if only whitespace changed.
            with self.inputs["reviewed_evidence"].open("ab") as stream:
                stream.write(b" ")
            return digest
        with self.assertRaisesRegex(ValueError, "public_digest_mismatch"):
            self.workflow(confirm=modify_before_signature, ask=lambda: self.fail("unexpected unlock"))
        self.assertEqual(len(self.prompts), 0)
        self.assertFalse(self.out.exists())

    def test_cli_inspect_no_password_and_root_pin_mismatch(self):
        self.fixture()
        args = ["inspect"]
        for key, value in self.inputs.items():
            if key != "crypto":
                args += ["--"+key.replace("_", "-"), str(value)]
        args += ["--openssl", str(self.crypto.path), "--openssl-sha256", self.crypto.sha]
        with redirect_stdout(StringIO()) as buf:
            self.assertEqual(cli.main(args), 0)
        self.assertFalse(json.loads(buf.getvalue())["root_signature_required"])
        args[args.index("--root-pin")+1] = "0"*64
        with redirect_stdout(StringIO()) as buf:
            self.assertEqual(cli.main(args), 1)
        self.assertFalse(json.loads(buf.getvalue())["ok"])
        self.assertFalse(self.out.exists())
