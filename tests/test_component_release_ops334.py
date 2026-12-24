"""Offline stage planner: disposable real signed pair; no fixed roots written."""
from copy import deepcopy
from pathlib import PureWindowsPath,PurePosixPath
from unittest import TestCase,mock

from amadeus import web_component_formal_activation as a
from amadeus import web_component_formal_dual as f
from amadeus import web_component_release_host333 as host
from tools import component_release_ops334 as ops
from tools import component_release_sign333 as sign
from tools import component_release_boot333 as boot
from tests import test_web_component_formal_dual280 as fx
from tests import test_web_component_formal_renewal320 as oldfx
from tests import test_web_component_formal_release_transition332 as fixture


class ReleaseOps334(TestCase):
    setUpClass=classmethod(fx.FormalDual280.setUpClass.__func__)
    setUp=oldfx.Renewal320.setUp
    sign=fx.FormalDual280.sign
    fence=fx.FormalDual280.fence
    boot=fx.FormalDual280.boot
    serve=fx.FormalDual280.serve
    signer=oldfx.Renewal320.signer
    stopped=oldfx.Renewal320.stopped
    sync=oldfx.Renewal320.sync
    sign_profile=oldfx.Renewal320.sign_profile
    cold=fixture.ReleaseTransition332.cold
    setup_cold=fixture.ReleaseTransition332.setup_cold
    apply=fixture.ReleaseTransition332.apply
    old_release=fixture.ReleaseTransition332.old_release
    new_release=fixture.ReleaseTransition332.new_release
    ev=fixture.ReleaseTransition332.ev

    @staticmethod
    def row(target,doc):
        raw=boot.canonical(doc)
        return {"target":str(target),"sha256":boot.h(raw),"bytes":len(raw),"document":doc}

    def arrange(self):
        self.cfg={};self.plans={};self.inspections={};self.captures={}
        for n in ops.NODES:
            root=(PureWindowsPath if n=="pc" else PurePosixPath)(ops.ROOTS[n])
            c={"node":n,"pair":self.pair,"epoch":self.epoch,"release":{"sha256":self.new_release},
               "activation":{"record":str(root/"boot-grant333.json")}}
            s={"node":n,"enrollment":str(root/"enrollment333.json")}
            d={"config":self.row(root/"operator-config333.json",c),"setup":self.row(root/"installation333.json",s)}
            pin={"operator_config":d["config"]["target"],"installation":d["setup"]["target"],
                 "config_sha256":d["config"]["sha256"],"installation_sha256":d["setup"]["sha256"],
                 "release_sha256":self.new_release,"root_pin":self.anchor.pinned_sha256,
                 "bootstrap_sha256":fx.digest("trusted new selector launcher")}
            d["pin"]=self.row(root/boot.NEW_PIN,pin)
            self.cfg[n]=a.digest(c)
            self.plans[n]={"format":ops.PREPARE,"generation":1,"node":n,"pair":self.pair,"epoch":self.epoch,
                "root":str(root),"documents":d,"comparison_predicted_only":True,"actual_protected_installation_verified":False,
                "startup_allowed":False,"external_channels_authorized":False,"deployment_ready":False,
                "stages":{"after_owner_signing":{"overwrite_allowed":False,"requires_verified_bundle":True,
                    "new_files":[{"target":str(root/name)} for name in ("enrollment333.json","boot-grant333.json",
                     "transition333.json","selector-approval333.json","reviewed-evidence333.json","pc-receipt333.json","cloud-receipt333.json")]},
                    "after_dual_apply":{"overwrite_allowed":False,"requires_both_verified_applied_receipts":True,
                    "new_files":[{"target":str(root/(z+"-applied333.json"))} for z in ops.NODES]}}}
        self.setup_cold()
        for n,p in self.plans.items():
            root=(PureWindowsPath if n=="pc" else PurePosixPath)(p["root"]);p["request"]=self.request
            d=p["documents"]
            cmp={"old_release_sha256":self.old_release,"new_release_sha256":self.new_release,
                 "old_config_sha256":self.g["config_sha256"][n],"new_config_sha256":self.cfg[n],
                 "old_evidence_sha256":self.g["evidence_sha256"][n],"new_evidence_sha256":self.ev[n],
                 "old_pin_sha256":fx.digest("old protected pin "+n),"new_pin_sha256":d["pin"]["sha256"],
                 "bootstrap_changed":True}
            p["comparison"]=cmp
            sel={"format":boot.SELECTOR_FORMAT,"generation":1,"retired_generation":0,"node":n,"pair":self.pair,
                 "epoch":self.epoch,"request":self.request,"retired_release_sha256":self.old_release,"release_sha256":self.new_release,
                 "old_pin_sha256":cmp["old_pin_sha256"],"new_pin_sha256":cmp["new_pin_sha256"],
                 "root_pin":self.anchor.pinned_sha256,"bootstrap_sha256":d["pin"]["document"]["bootstrap_sha256"]}
            d["selector"]=self.row(root/boot.SELECTOR,sel)
            self.inspections[n]={**self.meta(n),"compared":True,"comparison":deepcopy(cmp)}
            self.captures[n]={**self.meta(n),"receipt":self.receipts[n]}
        self.input=(self.profile,self.plans,self.inspections,self.captures)
        report,files=ops.signing_stage(*self.input);self.evidence=files["reviewed-evidence333.json"]
        sha=report["reviewed_evidence_sha256"]
        p=sign.selector_payload(self.profile,self.new,self.receipts,self.request,self.approved,self.evidence,sha)
        self.sel={"payload":p,"signature":self.signer("owner")(sign._selector_input(p))}
        _,_,ob=self.profile.validate()
        self.bundle={"format":sign.BUNDLE_FORMAT,"request":self.request,"old_binding":ob,"reviewed_evidence":self.evidence,
           "reviewed_evidence_sha256":sha,"receipts_sha256":{n:a.digest(self.receipts[n]) for n in ops.NODES},
           "enrollment":self.new.enrollment,"boot_grant":self.new.boot_grant,"release_transition":self.approved,
           "selector_approval":self.sel}

    def meta(self,n):
        return {"generation":1,"node":n,"retired_release_sha256":self.old_release,"release_sha256":self.new_release,
                "startup_allowed":False,"external_channels_authorized":False,"ready_for_run":False}

    def make_applied(self,n):
        out=self.apply(n)
        p={"format":host.APPLIED_FORMAT,"scope":host.APPLIED_SCOPE,"node":n,"pair":self.pair,"epoch":self.epoch,
           "request":self.request,"generation":1,"old_binding":self.sel["payload"]["old_binding"],"new_binding":out["binding"],
           "transition_sha256":a.digest(self.approved),"selector_approval_sha256":a.digest(self.sel),
           **self.sel["payload"]["nodes"][n],"location_sha256":self.receipts[n]["payload"]["location_sha256"],
           "sequence":out["sequence"],"applied_ms":f._now()}
        return {**self.meta(n),"applied_receipt":{"payload":p,"signature":self.signer(n)(host.applied_signature_input(p))}}

    def test_all_three_phases_real_signatures_no_overwrite_offline_only(self):
        self.arrange()
        report,files=ops.signing_stage(*self.input)
        self.assertFalse(report["startup_allowed"]);self.assertFalse(report["authorization_granted"])
        self.assertEqual(report["planned_argv_tail"],{})
        self.assertEqual(report["reviewed_evidence_sha256"],ops.digest_doc(self.evidence))
        self.assertEqual(set(files),{"pc-receipt333.json","cloud-receipt333.json","reviewed-evidence333.json"})
        stage=self.t/"signing";ops.write_staging(stage,report,files)
        snapshot={p.name:p.read_bytes() for p in stage.iterdir()}
        with self.assertRaisesRegex(ValueError,"new_staging"):ops.write_staging(stage,report,files)
        self.assertEqual(snapshot,{p.name:p.read_bytes() for p in stage.iterdir()})
        ar,af=ops.apply_stage(*self.input,self.bundle)
        self.assertFalse(ar["startup_allowed"]);self.assertEqual(len(af),7)
        for n in ops.NODES:
            self.assertEqual(len(ar["targets"][n]),7)
            self.assertEqual(ar["planned_argv_tail"][n][-3:],["apply","--request",self.request])
            self.assertEqual(ar["after_apply_argv_tail"][n][-3:],["inspect-applied","--request",self.request])
        self.assertEqual(ar["runtime_identity"]["cloud"],"same amadeus-component282.service User/Group; original LoadCredentialEncrypted=amadeus-node-317")
        first={"pc":self.make_applied("pc")}
        with self.assertRaises(ValueError):ops.run_stage(*self.input,self.bundle,first)
        first["cloud"]=self.make_applied("cloud")
        rr,rf=ops.run_stage(*self.input,self.bundle,first)
        self.assertFalse(rr["startup_allowed"]);self.assertTrue(rr["both_historical_completion_verified"])
        self.assertEqual(set(rf),{"pc-applied333.json","cloud-applied333.json"})
        self.assertTrue(all(v[-1]=="run-internal" for v in rr["planned_argv_tail"].values()))

    def test_declared_vs_actual_binding_and_signed_bundle_refusals(self):
        self.arrange()
        plans,bad,caps=deepcopy((self.plans,self.inspections,self.captures))
        bad["pc"]["comparison"]["new_evidence_sha256"]=fx.digest("wrong actual metadata")
        with self.assertRaisesRegex(ValueError,"actual_comparison_differs"):ops.signing_stage(self.profile,plans,bad,caps)
        plans,bad,caps=deepcopy((self.plans,self.inspections,self.captures))
        caps["pc"]["receipt"]["payload"]["ledger"]["sequence"]+=1
        with self.assertRaises(ValueError):ops.signing_stage(self.profile,plans,bad,caps)
        plans,bad,caps=deepcopy((self.plans,self.inspections,self.captures))
        plans["pc"]["documents"]["config"]["bytes"]+=1
        with self.assertRaisesRegex(ValueError,"document_digest"):ops.signing_stage(self.profile,plans,bad,caps)
        bundle=deepcopy(self.bundle);bundle["selector_approval"]["signature"]=bundle["release_transition"]["signature"]
        with self.assertRaises(ValueError):ops.apply_stage(*self.input,bundle)
        plans=deepcopy(self.plans)
        plans["pc"]["stages"]["after_owner_signing"]["new_files"].pop()
        with self.assertRaisesRegex(ValueError,"apply_target_allowlist"):
            ops.apply_stage(self.profile,plans,self.inspections,self.captures,self.bundle)
        applied={n:self.make_applied(n) for n in ops.NODES}
        applied["cloud"]["applied_receipt"]["payload"]["sequence"]+=1
        with self.assertRaises(ValueError):ops.run_stage(*self.input,self.bundle,applied)
