"""Synthetic immutable slots and fixed-selector stage boundaries; never installed paths."""
from copy import deepcopy
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase,mock
from uuid import uuid4
import zipfile

from tools import component_release_boot333 as boot


class Selector333(TestCase):
    def put(self,path,obj):
        path.write_bytes(boot.canonical(obj));return path

    def setUp(self):
        self.t=Path(self.enterContext(TemporaryDirectory(prefix="selector333-fixture-"))).resolve()
        self.old=self.t/"old";self.root=self.t/"new"
        self.old.mkdir();self.root.mkdir();self.launcher=self.root/boot.LAUNCHER
        self.launcher.write_bytes(b"# reviewed synthetic new launcher\n")
        self.old_launcher=self.old/boot.OLD_LAUNCHER
        self.old_launcher.write_bytes(b"# reviewed synthetic old launcher\n")
        self.review={"synthetic":True}
        self.review_path=self.put(self.t/"cold-review.json",self.review)
        self.ids={"node":"pc","pair":str(uuid4()),"epoch":str(uuid4())}
        self.pins={}
        for name,base,launch,num in (("old",self.old,self.old_launcher,332),("new",self.root,self.launcher,333)):
            slot=base/"slot";slot.mkdir();(slot/"amadeus").mkdir()
            rel="amadeus/__init__.py";data=("# synthetic "+name+"\n").encode("ascii")
            (slot/rel).write_bytes(data)
            rows=[{"path":rel,"bytes":len(data),"sha256":boot.h(data)}]
            manifest=boot.canonical({"format":f"amadeus-product-{num}-v1","mode":"offline-source-slot-not-deployed",
                                     "content_sha256":boot.h(boot.canonical(rows)),"files":rows})
            mark=f"MANIFEST{num}.json";(slot/mark).write_bytes(manifest)
            archive=base/"source.zip"
            with zipfile.ZipFile(archive,"w") as z:
                for filename,b in sorted(((rel,data),(mark,manifest))):z.writestr(filename,b)
            config=self.put(base/"config.json",{**self.ids,"activation":{"cold_backup_manifest":str(self.review_path)}})
            setup=self.put(base/"setup.json",{"fixture":name})
            pin={"format":"amadeus-operator-install-282-v1","slot":str(slot),"archive":str(archive),
                 "release_sha256":boot.h(archive.read_bytes()),"operator_config":str(config),
                 "config_sha256":boot.h(config.read_bytes()),"installation":str(setup),
                 "installation_sha256":boot.h(setup.read_bytes()),"root_pin":"a"*64,
                 "bootstrap_sha256":boot.h(launch.read_bytes())}
            self.pins[name]=pin
            self.put(base/(boot.FILE if name=="old" else boot.NEW_PIN),pin)
        self.selection={"format":boot.SELECTOR_FORMAT,"generation":1,"retired_generation":0,**self.ids,
                        "request":str(uuid4()),"retired_release_sha256":self.pins["old"]["release_sha256"],
                        "release_sha256":self.pins["new"]["release_sha256"],
                        "old_pin_sha256":boot.h(boot.canonical(self.pins["old"])),
                        "new_pin_sha256":boot.h(boot.canonical(self.pins["new"])),
                        "root_pin":"a"*64,"bootstrap_sha256":self.pins["new"]["bootstrap_sha256"]}
        self.selector_path=self.put(self.root/boot.SELECTOR,self.selection)
        # Actual admin paths/ACLs are not accessed: stub the ACL checker ONLY.
        # Exact archive, file, absolute path, manifest and JSON checks are real.
        self.acl=self.enterContext(mock.patch.object(boot,"admin_batch",side_effect=lambda paths:list(paths)))
        self.comparison={"old_release_sha256":self.selection["retired_release_sha256"],
                         "new_release_sha256":self.selection["release_sha256"],
                         "old_pin_sha256":self.selection["old_pin_sha256"],
                         "new_pin_sha256":self.selection["new_pin_sha256"],
                         "old_config_sha256":"1"*64,"new_config_sha256":"2"*64,
                         "old_evidence_sha256":"3"*64,"new_evidence_sha256":"4"*64,
                         "bootstrap_changed":True}
        self.compare=mock.Mock(return_value=self.comparison)
        self.host=mock.Mock()
        self.capture={"payload":{**self.ids,"request":self.selection["request"]},"signature":"11"*64}
        self.host.capture.return_value=self.capture

    def loaded(self):return boot._inputs(self.root,self.old,self.launcher)

    def invoke(self,action,request=None):
        selection,inputs,review=self.loaded()
        return boot._invoke(self.root,selection,inputs,review,action,request,self.compare,self.host)

    def evidence(self):
        s=self.selection;req=s["request"]
        receipts={n:{"payload":{**self.ids,"node":n,"request":req,"location_sha256":loc*64,
                                 "ledger":{"sequence":4}},"signature":"11"*64} for n,loc in (("pc","a"),("cloud","b"))}
        for n,r in receipts.items():self.put(self.root/(n+"-receipt333.json"),r)
        transition={"payload":{"until_ms":123456789},"signature":"22"*64}
        self.put(self.root/"transition333.json",transition)
        keys=("old_config_sha256","new_config_sha256","old_evidence_sha256","new_evidence_sha256",
              "old_pin_sha256","new_pin_sha256")
        row={k:self.comparison[k] for k in keys}
        evidence={"format":"amadeus-s5-release-evidence-review-333-v1","request":req,
                  "releases":{"old":s["retired_release_sha256"],"new":s["release_sha256"]},
                  "nodes":{"pc":row,"cloud":row}}
        self.put(self.root/"reviewed-evidence333.json",evidence)
        o={k:s[k] for k in ("request","pair","epoch","generation","retired_release_sha256","release_sha256")}
        o.update({"format":"amadeus-s5-release-selector-approval333-v1","scope":"same-identities-release-pin-selection",
                  "external_channels_authorized":False,"old_binding":"c"*64,"new_binding":"d"*64,
                  "transition_sha256":boot._digest(transition),
                  "receipts_sha256":{n:boot._digest(r) for n,r in receipts.items()},
                  "reviewed_evidence_sha256":boot.h(boot.canonical(evidence)),"until_ms":123456789,
                  "nodes":{n:{k:s[k] for k in ("old_pin_sha256","new_pin_sha256")} for n in ("pc","cloud")}})
        owner={"payload":o,"signature":"33"*64}
        self.put(self.root/"selector-approval333.json",owner)
        self.host.apply.return_value={"node":s["node"],"startup_allowed":False,"external_channels_authorized":False}
        self.applied={}
        for n in ("pc","cloud"):
            self.applied[n]={"payload":{**{k:s[k] for k in ("pair","epoch","request","generation","old_pin_sha256","new_pin_sha256")},
                               "node":n,"format":"amadeus-s5-release-applied333-v1","scope":"same-identities-release-applied",
                               "old_binding":o["old_binding"],"new_binding":o["new_binding"],
                               "transition_sha256":o["transition_sha256"],"selector_approval_sha256":boot._digest(owner),
                               "location_sha256":receipts[n]["payload"]["location_sha256"],"sequence":5,"applied_ms":123456700},
                              "signature":"44"*64}
        self.host.signed_applied_receipt.return_value=self.applied[s["node"]]
        self.host.verify_applied_pair.return_value={"historical_completion_verified":True,"startup_allowed":False,
            "external_channels_authorized":False,"pair":s["pair"],"epoch":s["epoch"],"binding":o["new_binding"]}
        return receipts,transition,evidence,owner

    def test_verified_two_slots_capture_and_no_run(self):
        inspected=self.invoke("inspect")
        self.assertFalse(inspected["startup_allowed"])
        self.assertEqual(inspected["comparison"],self.comparison)
        self.host.capture.assert_not_called()
        result=self.invoke("capture",self.selection["request"])
        self.assertEqual(result["receipt"],self.capture)
        self.assertFalse(result["startup_allowed"])
        self.host.capture.assert_called_once()
        self.assertEqual(self.host.capture.call_args.kwargs,{"request":self.selection["request"]})
        self.host.apply.assert_not_called()
        with self.assertRaisesRegex(ValueError,"selector_run_not_authorized"):self.invoke("run")

    def test_slot_bytes_and_extra_paths_rejected_before_compare(self):
        p=self.root/"slot"/"amadeus"/"__init__.py"
        old=p.read_bytes();p.write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError,"boot_slot_bytes"):self.invoke("inspect")
        p.write_bytes(old);(p.parent/"extra.py").write_bytes(b"# extra")
        with self.assertRaisesRegex(ValueError,"boot_slot_extra"):self.invoke("inspect")
        self.compare.assert_not_called();self.host.apply.assert_not_called()

    def test_immutable_old_pin_launcher_and_acl_checks(self):
        old_pin=self.old/boot.FILE;raw=old_pin.read_bytes()
        tampered=deepcopy(self.pins["old"]);tampered["root_pin"]="b"*64
        old_pin.write_bytes(boot.canonical(tampered))
        with self.assertRaisesRegex(ValueError,"selector_exact_pins"):self.invoke("inspect")
        old_pin.write_bytes(raw)
        launcher=self.launcher.read_bytes();self.launcher.write_bytes(b"tampered")
        with self.assertRaisesRegex(ValueError,"selector_bootstrap_identity"):self.invoke("inspect")
        self.launcher.write_bytes(launcher)
        old_child=self.old/"slot"/"amadeus"/"__init__.py"
        def refuse(paths):
            if old_child in list(paths):raise ValueError("admin_control_permissions")
        self.acl.side_effect=refuse
        with self.assertRaisesRegex(ValueError,"admin_control_permissions"):self.invoke("inspect")
        self.compare.assert_not_called()

    def test_no_downgrade_or_old_pin_recreate(self):
        for change,code in (({"generation":0},"selector_generation"),
                            ({"generation":2},"selector_generation"),
                            ({"release_sha256":self.selection["retired_release_sha256"]},"selector_no_downgrade")):
            with self.subTest(change=change):
                self.put(self.selector_path,{**self.selection,**change})
                with self.assertRaisesRegex(ValueError,code):self.invoke("inspect")
        self.put(self.selector_path,self.selection)
        (self.old/boot.FILE).unlink()
        with self.assertRaises(OSError):self.invoke("capture",self.selection["request"])
        self.assertFalse((self.old/boot.FILE).exists())
        self.host.capture.assert_not_called()

    def test_wrong_request_or_comparison_blocks_host(self):
        with self.assertRaisesRegex(ValueError,"selector_wrong_request"):self.invoke("capture",str(uuid4()))
        self.compare.assert_not_called()
        self.compare.return_value={**self.comparison,"new_pin_sha256":"f"*64}
        with self.assertRaisesRegex(ValueError,"selector_comparison_binding"):self.invoke("capture",self.selection["request"])
        self.host.capture.assert_not_called()

    def test_missing_or_wrong_exact_approval_no_apply(self):
        req=self.selection["request"]
        with self.assertRaises(OSError):self.invoke("apply",req)
        _,_,_,owner=self.evidence()
        original=deepcopy(owner)
        for k,v,code in (("generation",0,"selector_owner_exact_pin"),
                         ("external_channels_authorized",True,"selector_owner_exact_approval"),
                         ("until_ms",123456790,"selector_owner_exact_approval"),
                         ("transition_sha256","a"*64,"selector_owner_exact_approval")):
            with self.subTest(k=k):
                owner=deepcopy(original);owner["payload"][k]=v
                self.put(self.root/"selector-approval333.json",owner)
                with self.assertRaisesRegex(ValueError,code):self.invoke("apply",req)
        owner=deepcopy(original);owner["payload"]["nodes"]["pc"]["new_pin_sha256"]="f"*64
        self.put(self.root/"selector-approval333.json",owner)
        with self.assertRaisesRegex(ValueError,"selector_owner_exact_pin"):self.invoke("apply",req)
        self.put(self.root/"selector-approval333.json",original)
        (self.root/"cloud-receipt333.json").unlink()
        with self.assertRaises(OSError):self.invoke("apply",req)
        self.host.apply.assert_not_called()

    def test_only_exact_authorized_handoff_then_local_receipt_never_run(self):
        req=self.selection["request"]
        receipts,transition,evidence,owner=self.evidence()
        # The mock stands in for the independent host cryptographic check;
        # its rejection must propagate rather than becoming local success.
        self.host.apply.side_effect=ValueError("activation_bad_signature")
        with self.assertRaisesRegex(ValueError,"activation_bad_signature"):self.invoke("apply",req)
        self.host.apply.side_effect=None
        result=self.invoke("apply",req)
        self.assertFalse(result["ready_for_run"])
        self.assertEqual(self.host.apply.call_args.kwargs,
                         {"request":req,"receipts":receipts,"approval":transition,
                          "selector_approval":owner,"reviewed_evidence":evidence,
                          "reviewed_evidence_sha256":boot.h(boot.canonical(evidence))})
        after=self.invoke("inspect-applied",req)
        self.assertFalse(after["ready_for_run"])
        self.host.signed_applied_receipt.assert_called_once()
        # The non-starting dispatch API cannot be used to activate a runtime.
        with self.assertRaisesRegex(ValueError,"selector_run_not_authorized"):self.invoke("run-internal")

    def test_durable_run_requires_both_applied_files_and_verified_pair(self):
        self.evidence()
        entry=mock.Mock()
        def run():
            s,i,r=self.loaded()
            return boot._run_internal(self.root,s,i,r,self.compare,self.host,entry)
        with mock.patch.object(boot,"_profile",side_effect=lambda *a:mock.Mock()):
            with self.assertRaises(OSError):run()
            self.put(self.root/"pc-applied333.json",self.applied["pc"])
            with self.assertRaises(OSError):run()
            self.host.verify_applied_pair.assert_not_called()
            entry.installed_run.assert_not_called()
            wrong=deepcopy(self.applied["cloud"]);wrong["payload"]["sequence"]=4
            self.put(self.root/"cloud-applied333.json",wrong)
            with self.assertRaisesRegex(ValueError,"selector_applied_binding"):run()
            self.host.verify_applied_pair.assert_not_called()
            self.put(self.root/"cloud-applied333.json",self.applied["cloud"])
            self.host.verify_applied_pair.side_effect=ValueError("activation_bad_signature")
            with self.assertRaisesRegex(ValueError,"activation_bad_signature"):run()
            entry.installed_run.assert_not_called()
            self.host.verify_applied_pair.side_effect=None
            self.host.verify_applied_pair.return_value["historical_completion_verified"]=False
            with self.assertRaisesRegex(ValueError,"selector_durable_pair_verification"):run()
            entry.installed_run.assert_not_called()
            self.host.verify_applied_pair.return_value["historical_completion_verified"]=True
            run()
        entry.installed_run.assert_called_once()
        args,kwargs=entry.installed_run.call_args
        self.assertEqual(args[0],"run-internal")
        proof=kwargs["release_activation"]
        self.assertEqual(proof["applied_receipts"],self.applied)
        self.assertEqual(proof["actual_old_pin_sha256"],self.selection["old_pin_sha256"])
        self.assertEqual(proof["actual_new_pin_sha256"],self.selection["new_pin_sha256"])

    def test_entry_rejects_direct_run_missing_release_proof_or_extra_channels(self):
        from amadeus import web_component_operator_entry as entry,web_component_release_host333 as host
        from pathlib import Path
        root=boot.ROOT
        launcher=str(root/boot.LAUNCHER)
        fields={"old","request","receipts","approval","reviewed_evidence","reviewed_evidence_sha256",
                "selector_approval","applied_receipts","actual_old_pin_sha256","actual_new_pin_sha256"}
        proof=dict.fromkeys(fields,"synthetic")
        with mock.patch.object(sys.modules["__main__"],"__file__",launcher,create=True),\
                mock.patch.object(host,"_trusted_origin") as origin:
            with self.assertRaisesRegex(ValueError,"operator_release_activation_required"):
                entry._release_activation_context("run-internal",{},None)
            with self.assertRaisesRegex(ValueError,"operator_release_activation_required"):
                entry._release_activation_context("run-internal",{},{"activation_ready":True})
            with self.assertRaisesRegex(ValueError,"operator_release_activation_required"):
                entry._release_activation_context("run-internal-qq",{},proof)
            origin.assert_not_called()
            self.assertIs(entry._release_activation_context("run-internal",{},proof),host)
            origin.assert_called_once()
        with mock.patch.object(sys.modules["__main__"],"__file__",str(self.t/"untrusted.py"),create=True):
            with self.assertRaisesRegex(ValueError,"operator_release_activation_required"):
                entry._release_activation_context("run-internal",{},None)
            with self.assertRaisesRegex(ValueError,"operator_release_activation_required"):
                entry._release_activation_context("run-internal",{},proof)


        with mock.patch.object(sys.modules["__main__"],"__file__",str(boot.OLD_ROOT/boot.OLD_LAUNCHER),create=True):
            with self.assertRaisesRegex(ValueError,"operator_release_activation_required"):
                entry._release_activation_context("run-internal",{},None)
