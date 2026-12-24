"""Synthetic metadata-only review tests. No installed state or private keys."""
from copy import deepcopy
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from uuid import uuid4

from amadeus import web_component_release_install333 as r
from amadeus import web_component_operator_host as op
from amadeus import web_component_operator_entry as ent
from tools import component_control_boot282 as boot


class InstallReview333(unittest.TestCase):
    def setUp(self):
        self.t=Path(self.enterContext(TemporaryDirectory(prefix="amadeus-install-review333-"))).resolve()
        path=lambda p:str(self.t/p)
        self.node="pc" if os.name=="nt" else "cloud"
        qq=(None if self.node=="pc" else {"policy":"preserve-held-no-send",
            "files":{k:path("legacy/qq-"+k+".db") for k in op.QQ_FIELDS},
            "cold":{k:path("cold/qq-"+k+".db") for k in op.QQ_FIELDS}})
        self.review_path=self.t/"review.json"
        selection=self.t/"selection.json";selection.write_bytes(b'{"synthetic":"selection"}')
        conversion=self.t/"conversion.json";conversion.write_bytes(b'{"synthetic":"conversion"}')
        self.config={"format":op.FORMAT,"purpose":"formal-plan","pair":str(uuid4()),"epoch":str(uuid4()),
            "node":self.node,"platform":"windows" if os.name=="nt" else "linux","fixture_root":None,
            "witness_mode":"dual-node-mutual",
            "target":{"state":path("state"),"floor":path("floor/state.db"),"witness":path("witness/state.db"),
                      "browser_cert":path("browser/cert"),"browser_key":path("browser/key"),"browser_port":5441},
            "sync":{"receipt":path("receipt/native.db"),"ca":path("sync/ca"),"cert":path("sync/cert"),
                    "key":path("sync/key"),"local_pin":"1"*64,"peer_pin":"2"*64,"port":5442,
                    "poll_seconds":1 if self.node=="pc" else None},
            "legacy":{"directory":path("legacy"),"business":path("legacy/business.db"),
                      "sync":path("legacy/sync.db"),"cold_business":path("cold/business.db"),
                      "cold_sync":path("cold/sync.db"),"freeze":path("legacy/freeze.json")},
            "qq":qq,"release":{"artifact":path("old.zip"),"sha256":"3"*64},
            "capabilities":{"llm":{"kind":"disabled","model":None},"speech":{"kind":"disabled","voice":None},
                "asr":{"kind":"disabled","model":None},"vision":{"kind":"disabled"},
                "avatar":{"kind":"disabled","path":None,"sha256":None},
                "memory":{"planner":False,"summary":False,"semantic":False,"token_meter":False}},
            "selection":{"policy":"all_eligible","classification_sha256":"4"*64,"selection_sha256":"5"*64,
                         "manifest":str(selection)},
            "activation":{"record":path("old-grant.json"),"cold_backup_manifest":str(self.review_path),
                          "peer_readiness":str(conversion),"old_writer_proof":path("retired.json")}}
        lane=lambda k,peer:{"ca":path(k+"/ca"),"cert":path(k+"/cert"),"key":path(k+"/key"),"peer_sha256":peer*64}
        self.setup={"format":ent.INSTALL,"node":self.node,"root_public":path("root.json"),
                    "enrollment":path("enrollment.json"),"openssl":path("trusted-openssl"),
                    "openssl_sha256":"6"*64,"device_identity":path("device-identity"),"ledger":path("ledger/peer.db"),
                    "ledger_floor":path("ledger-floor/peer.db"),"retirement_sha256":"7"*64,
                    "server_lane":lane("server","8"),"client_lane":lane("client","9"),
                    "listen_port":5443,"peer_port":5444}
        self.review={"format":ent.REVIEW,"inspection_only":True,"startup_allowed":False,
            "pair":self.config["pair"],"classification_sha256":"4"*64,"selection_sha256":"5"*64,
            "selection_file_sha256":boot.h(selection.read_bytes()),"conversion_file_sha256":boot.h(conversion.read_bytes())}
        self.review_path.write_bytes(boot.canonical(self.review))
        self.next_config=deepcopy(self.config)
        self.next_config["release"]={"artifact":path("new.zip"),"sha256":"a"*64}
        self.next_config["activation"]["record"]=path("new-grant.json")
        self.next_setup=deepcopy(self.setup)
        # New enrollment path allowed; all role and time validation remains
        # under the signed enrollment profile verifier, not this metadata helper.
        self.next_setup["enrollment"]=path("new-enrollment.json")
        self.old_att={"release_sha256":"3"*64,"manifest_sha256":"b"*64,"files":297}
        self.new_att={"release_sha256":"a"*64,"manifest_sha256":"c"*64,"files":299}
        self.old_pin={"format":"amadeus-operator-install-282-v1","slot":path("old-slot"),
                      "archive":path("old.zip"),"release_sha256":"3"*64,
                      "operator_config":path("old-config.json"),"installation":path("old-setup.json"),
                      "config_sha256":"0"*64,"installation_sha256":"0"*64,
                      "root_pin":"d"*64,"bootstrap_sha256":"e"*64}
        self.new_pin={**self.old_pin,"slot":path("new-slot"),"archive":path("new.zip"),
                      "release_sha256":"a"*64,"operator_config":path("new-config.json"),
                      "installation":path("new-setup.json")}

    def inputs(self):
        a,b,c,d=map(boot.canonical,(self.config,self.next_config,self.setup,self.next_setup))
        old={**self.old_pin,"config_sha256":boot.h(a),"installation_sha256":boot.h(c)}
        new={**self.new_pin,"config_sha256":boot.h(b),"installation_sha256":boot.h(d)}
        return [old,new,a,b,c,d,self.old_att,self.new_att,self.review]

    def compare(self):
        return r.review_install_pair(*self.inputs())

    def test_exact_binding_and_bootstrap_flag(self):
        x=self.compare()
        old,new,*_=self.inputs()
        self.assertEqual(x["old_pin_sha256"],boot.h(boot.canonical(old)))
        self.assertEqual(x["new_pin_sha256"],boot.h(boot.canonical(new)))
        self.assertEqual(x["old_config_sha256"],op.parse_config(self.config).digest)
        self.assertEqual(x["new_config_sha256"],op.parse_config(self.next_config).digest)
        self.assertNotEqual(x["new_evidence_sha256"],x["old_evidence_sha256"])
        self.assertFalse(x["bootstrap_changed"])
        self.new_pin["bootstrap_sha256"]="f"*64
        y=self.compare()
        self.assertTrue(y["bootstrap_changed"])
        self.assertNotEqual(x["new_pin_sha256"],y["new_pin_sha256"])
        # Bootstrap change is NOT captured by the old native evidence; the
        # extra exact owner-approved pin digest at the selector is mandatory.
        self.assertEqual(x["new_evidence_sha256"],y["new_evidence_sha256"])
        self.assertEqual(y,r.review_install_pair(*[boot.canonical(v) if i<2 else v
                                                   for i,v in enumerate(self.inputs())]))

    def test_unapproved_routes_paths_and_ports_refused(self):
        original=deepcopy(self.next_config)
        for group,key,value in (
            ("capabilities","llm",{"kind":"pc-local" if self.node=="pc" else "pc-bridge","model":"other:1"}),
            ("target","state",str(self.t/"other-state")),
            ("target","browser_port",5448),
            ("sync","peer_pin","f"*64),
            ("legacy","cold_business",str(self.t/"other-cold.bin")),
            ("activation","old_writer_proof",str(self.t/"different-retired.json")),
            ("selection","classification_sha256","f"*64)):
            self.next_config=deepcopy(original);self.next_config[group][key]=value
            with self.subTest(group=group,key=key):
                with self.assertRaisesRegex(ValueError,"release_install_config_scope_changed"):
                    self.compare()

    def test_identity_paths_setup_and_lane_changes_refused(self):
        original=deepcopy(self.next_setup)
        for key,value in (("root_public",str(self.t/"different-root.json")),
                          ("device_identity",str(self.t/"different-identity")),
                          ("openssl_sha256","f"*64),("ledger",str(self.t/"different-peer.db")),
                          ("ledger_floor",str(self.t/"different-floor.db")),("retirement_sha256","f"*64),
                          ("listen_port",5490),("server_lane",{**self.setup["server_lane"],"peer_sha256":"f"*64})):
            self.next_setup=deepcopy(original);self.next_setup[key]=value
            with self.subTest(key=key):
                with self.assertRaisesRegex(ValueError,"release_install_setup_scope_changed"):
                    self.compare()

    def test_bad_raw_document_and_attestation_refused(self):
        inputs=self.inputs();inputs[3]+=b"\n"
        with self.assertRaisesRegex(ValueError,"release_install_document_digest"):
            r.review_install_pair(*inputs)
        inputs=self.inputs()
        # Duplicate JSON member with a deliberately matching byte digest.
        inputs[3]=inputs[3][:-2]+b',"purpose":"formal-plan"}\n'
        inputs[1]["config_sha256"]=boot.h(inputs[3])
        with self.assertRaisesRegex(ValueError,"boot_duplicate"):
            r.review_install_pair(*inputs)
        self.new_att["release_sha256"]="0"*64
        with self.assertRaisesRegex(ValueError,"release_install_attestation"):
            self.compare()

    def test_reused_pins_slots_old_grant_and_cold_lineage_refused(self):
        oldnew=deepcopy(self.new_pin)
        for key,value,reason in (
            ("root_pin","0"*64,"release_install_root_changed"),
            ("slot",self.old_pin["slot"],"release_install_separate_slots"),
            ("operator_config",self.old_pin["operator_config"],"release_install_immutable_documents"),
            ("installation",self.old_pin["installation"],"release_install_immutable_documents"),
            ("release_sha256",self.old_pin["release_sha256"],"release_install_distinct_release_required")):
            self.new_pin=deepcopy(oldnew);self.new_pin[key]=value
            with self.subTest(key=key):
                with self.assertRaisesRegex(ValueError,reason):
                    self.compare()
        self.new_pin=oldnew
        self.next_config["activation"]["record"]=self.config["activation"]["record"]
        with self.assertRaisesRegex(ValueError,"release_install_new_signed_grant_path_required"):
            self.compare()
        self.next_config["activation"]["record"]=str(self.t/"new-grant.json")
        self.review_path.write_bytes(boot.canonical({**self.review,"synthetic_change":True}))
        with self.assertRaisesRegex(ValueError,"release_install_cold_review_mismatch"):
            self.compare()


if __name__=="__main__":
    unittest.main()

