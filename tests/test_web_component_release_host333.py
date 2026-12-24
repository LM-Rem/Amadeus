"""One real local cold host per OS, paired disposable remote store/receipt.

No fixed OS root created or touched. Only the externally attested bootstrap,
host administrative-session observation, formal retirement layout selector, and
managed runtime credential source are simulated. The real retirement evidence,
retired source locks, SQLite lease/floor, OpenSSL signatures and actual source
archive byte attestation are exercised using isolated disposable paths.
"""
from contextlib import ExitStack
from copy import deepcopy
from hashlib import sha256
from pathlib import Path
from unittest import TestCase,mock
import os,zipfile

from amadeus import web_component_release_host333 as h
from amadeus import web_component_formal_release_transition332 as r
from amadeus import web_component_formal_activation as a
from amadeus import web_component_formal_dual as f
from amadeus import web_component_operator_host as op
from amadeus import web_component_operator_entry as entry
from amadeus import web_component_release_install333 as install
from amadeus import web_component_candidate_provision as prepare
from amadeus import web_component_persistent_host as ph
from amadeus.web_component_legacy_fence283 import LegacyPathFence
from amadeus.web_component_external_witness import ComponentExternalWitness
from tools import component_control_boot282 as boot
from tools import component_release_sign333 as sign
from tests import test_web_component_formal_renewal320 as support
from tests import test_web_component_formal_dual280 as fx
from tests import test_web_component_release_install333 as metadata
from tests import test_web_component_legacy_fence283 as legacy


class ReleaseHost333(TestCase):
    setUpClass=classmethod(fx.FormalDual280.setUpClass.__func__)
    sign=fx.FormalDual280.sign
    fence=fx.FormalDual280.fence
    boot=fx.FormalDual280.boot
    serve=fx.FormalDual280.serve
    signer=support.Renewal320.signer
    stopped=support.Renewal320.stopped
    sign_profile=support.Renewal320.sign_profile

    def _archive(self,pin,version):
        slot=Path(pin["slot"]);slot.mkdir()
        archive=Path(pin["archive"])
        payload=b"synthetic source attestation "+str(version).encode("ascii")
        rows=[{"path":"test.txt","bytes":len(payload),"sha256":boot.h(payload)}]
        doc={"format":"amadeus-product-"+str(version)+"-v1","mode":"offline-source-slot-not-deployed",
             "content_sha256":boot.h(boot.canonical(rows)),"files":rows}
        manifest="MANIFEST"+str(version)+".json"
        with zipfile.ZipFile(archive,"w",compression=zipfile.ZIP_STORED) as z:
            z.writestr(manifest,boot.canonical(doc));z.writestr("test.txt",payload)
        (slot/manifest).write_bytes(boot.canonical(doc));(slot/"test.txt").write_bytes(payload)
        pin["release_sha256"]=boot.h(archive.read_bytes())
        return boot.verify(slot,archive,pin["release_sha256"])

    def setUp(self):
        support.Renewal320.setUp(self)
        self.m=metadata.InstallReview333()
        self.m.setUp();self.addCleanup(self.m.doCleanups)
        m=self.m;self.node=n=m.node;self.other="pc" if n=="cloud" else "cloud"
        # Prepare a true original installed native layout, using only the
        # disposable fixture data created above, and actual same inode.
        state=self.files[n]["data"].parent;self.stores[n].close()
        src=self.files[n]["data"];newdata=state/ph.DATA
        src.rename(newdata);self.files[n]["data"]=newdata
        self.stores[n]=ph.WitnessBoundStore(newdata,self.files[n]["floor"],pair=self.pair,node=n,witness=self.witness[n])
        self.addCleanup(self.stores[n].close)
        fx.put(state/ph.MARKER,{"format":ph.FORMAT,"purpose":"operator-candidate","pair":self.pair,"node":n})
        (state/ph.INDEX).write_bytes(b"disposable unused derived index");(state/ph.INDEX).chmod(0o600)
        (state/ph.ADMIN).mkdir(mode=0o700)
        for p in ("cert","key"):
            fpath=m.t/"browser"/p;fpath.parent.mkdir(exist_ok=True,mode=0o700)
            fpath.write_bytes(b"synthetic browser unused");fpath.chmod(0o600)
        c=m.config
        c.update(pair=self.pair,epoch=self.epoch)
        c["target"].update(state=str(state),floor=str(self.files[n]["floor"]),witness=str(self.files[n]["witness"]))
        # Retire actual disposable original-shaped SQLite files and hold them
        # against concurrent writers via the existing #283 guard.
        retired=legacy.LegacyRetirement283();retired.setUp();self.addCleanup(retired.doCleanups)
        retired.pair=self.pair;retired.epoch=self.epoch
        layout=retired.example(n)
        for k,p in retired.retired.items():p.chmod(0o600);p.parent.chmod(0o700)
        retirement,kwargs=retired.capture(layout)
        self.retired=retired
        cold=m.t/"cold";cold.mkdir(mode=0o700);expected={}
        for k,p in retired.retired.items():
            if k=="owner":continue
            dest=cold/(k+".db");dest.write_bytes(p.read_bytes());dest.chmod(0o600)
            if k in ("business","sync"):
                c["legacy"][k]=str(p);c["legacy"]["cold_"+k]=str(dest);expected[n+"/"+k]=boot.h(dest.read_bytes())
            else:
                c["qq"]["files"][k]=str(p);c["qq"]["cold"][k]=str(dest);expected["qq/"+k]=boot.h(dest.read_bytes())
        c["legacy"]["directory"]=str(Path(layout["slots"]["business"]["retired"]))
        c["legacy"]["freeze"]=layout["slots"]["business"]["old"]
        c["activation"]["old_writer_proof"]=str(retirement)
        m.review.update(pair=self.pair,file_hashes=expected,target_manifest=fx.digest("original target"),
                        replay_projection={"not_used":"after first activation"})
        m.review_path.write_bytes(boot.canonical(m.review))
        # Both immutable source archives really verify their complete bytes.
        m.old_att=self._archive(m.old_pin,321);m.new_att=self._archive(m.new_pin,333)
        c["release"]={"artifact":m.old_pin["archive"],"sha256":m.old_pin["release_sha256"]}
        m.next_config=deepcopy(c)
        m.next_config["release"]={"artifact":m.new_pin["archive"],"sha256":m.new_pin["release_sha256"]}
        m.next_config["activation"]["record"]=str(m.t/"new-grant.json")
        m.setup.update(root_public=str(self.base/"root"/"public.json"),openssl=str(self.crypto.path),
                       openssl_sha256=self.crypto.sha,device_identity=str(self.base/n),
                       retirement_sha256=kwargs["expected_sha256"],ledger=str(self.files[n]["peer"]),
                       ledger_floor=str(self.files[n]["peerfloor"]))
        m.next_setup=deepcopy(m.setup);m.next_setup["enrollment"]=str(m.t/"new-enrollment.json")
        m.old_pin["root_pin"]=m.new_pin["root_pin"]=self.anchor.pinned_sha256
        self.inputs=m.inputs()[:-1];self.cmp=install.review_install_pair(*self.inputs,m.review)
        oc,ng,self.remote_cfg,self.remote_ev=(self.cmp["old_config_sha256"],self.cmp["old_evidence_sha256"],
            fx.digest("new remote configuration"),fx.digest("new remote evidence"))
        oldgrant=deepcopy(self.g);oldgrant["config_sha256"][n]=oc;oldgrant["evidence_sha256"][n]=ng
        # A real longer original grant lets the cold receipt expire first.
        deadline=f._now()+3*86400000;self.e["until_ms"]=deadline;oldgrant["until_ms"]=deadline
        self.profile=self.sign_profile(self.e,oldgrant);self.en=self.profile.enrollment
        self.grant=self.profile.boot_grant;self.g=self.grant["payload"]
        fx.put(Path(m.setup["enrollment"]),self.en)
        fx.put(Path(c["activation"]["record"]),self.grant)
        fx.put(state/prepare.PROOF,prepare._proof(m.review,oc,m.setup["retirement_sha256"],
               m.review["target_manifest"],fx.digest("original inspection"),self.epoch))
        pc=self.boot("pc");cl=self.boot("cloud");srv=self.serve("cloud")
        pc.reconcile(srv.server_port,self.lanes["cloud"][1])
        self.original={z:self.ledgers[z].report() for z in r.NODES}
        self.stopped(srv)
        self.before={z:support.native_hashes(self.files[z]) for z in r.NODES}
        self.request=fx.uid()
        self.creds=mock.Mock(return_value=(self.secret,"synthetic unused browser password"))
        # Real checkout must fail before touching runtime or even credentials.
        with mock.patch.object(h,"credentials",self.creds),self.assertRaisesRegex(ValueError,"fixed_launcher"):
            h.capture(*self.inputs,request=self.request)
        self.creds.assert_not_called()
        real=LegacyPathFence.from_manifest
        stack=self.enterContext(ExitStack())
        stack.enter_context(mock.patch.object(h,"_trusted_origin"))
        stack.enter_context(mock.patch.object(h.preparation,"_admin_session",return_value=False))
        stack.enter_context(mock.patch.object(h,"credentials",self.creds))
        # Only the outer OS formal layout selector is adapted to the
        # disposable fixtures; real manifest, actual marker, file identities,
        # retired source hashes+locks and masks are not mocked.
        stack.enter_context(mock.patch.object(h.LegacyPathFence,"from_manifest",
                            side_effect=lambda path,**kw:real(path,**kw,profile="synthetic")))
        self.receipts={n:h.capture(*self.inputs,request=self.request)}
        remote=self.other;p=self.files[remote]
        with r.ColdReleaseNode(self.profile,node=remote,data=p["data"],floor=p["floor"],witness=p["witness"],
            ledger=p["peer"],ledger_floor=p["peerfloor"],config_sha256=self.g["config_sha256"][remote],
            evidence_sha256=self.g["evidence_sha256"][remote],signer=self.signer(remote),fence_check=lambda:None,
            old_release_sha256=m.old_pin["release_sha256"],new_release_sha256=m.new_pin["release_sha256"],
            new_config_sha256=self.remote_cfg,new_evidence_sha256=self.remote_ev) as source:
            self.receipts[remote]=source.capture(self.request)
        grant=deepcopy(self.g);grant["approval"]=fx.uid()
        grant["config_sha256"]={n:self.cmp["new_config_sha256"],remote:self.remote_cfg}
        grant["evidence_sha256"]={n:self.cmp["new_evidence_sha256"],remote:self.remote_ev}
        self.new=f.FormalDualProfile(self.anchor,self.en,self.sign("boot-grant",grant),self.crypto)
        fx.put(Path(m.next_setup["enrollment"]),self.new.enrollment)
        fx.put(Path(m.next_config["activation"]["record"]),self.new.boot_grant)
        p=r.review(self.profile,self.new,self.receipts,self.request)
        approval=r.sign_owner(self.profile,self.new,self.receipts,self.request,self.signer("owner"),confirmed_digest=a.digest(p))
        evidence={"format":sign.REVIEW_FORMAT,"request":self.request,"releases":p["releases"],"nodes":{
            n:{k:self.cmp[k] for k in sign.NODE_KEYS},
            remote:{"old_config_sha256":self.g["config_sha256"][remote],"new_config_sha256":self.remote_cfg,
                "old_evidence_sha256":self.g["evidence_sha256"][remote],"new_evidence_sha256":self.remote_ev,
                "old_pin_sha256":fx.digest("old remote pin"),"new_pin_sha256":fx.digest("new remote pin")}}}
        sha=sign.tls.sha(sign.tls.json_raw(evidence))
        sel=sign.selector_payload(self.profile,self.new,self.receipts,self.request,approval,evidence,sha)
        selector={"payload":sel,"signature":self.signer("owner")(sign._selector_input(sel))}
        self.kw=dict(request=self.request,receipts=self.receipts,approval=approval,reviewed_evidence=evidence,
                     reviewed_evidence_sha256=sha,selector_approval=selector)

    def test_real_cold_scope_exact_selector_then_durable_node_receipt(self):
        self.assertEqual(self.creds.call_args.args[0],{"node":self.node,"pair":self.pair,
            "epoch":self.epoch,"root_pin":self.anchor.pinned_sha256})
        self.assertNotIn("provision",self.creds.call_args.kwargs)
        with self.assertRaisesRegex(ValueError,"not_exactly_applied"):
            h.signed_applied_receipt(*self.inputs,**self.kw)
        result=h.apply(*self.inputs,**self.kw)
        self.assertTrue(result["changed"]);self.assertFalse(result["startup_allowed"])
        self.assertEqual(result["sequence"],self.original[self.node]["sequence"]+1)
        self.assertFalse(h.apply(*self.inputs,**self.kw)["changed"])
        self.assertTrue(h.inspect_applied(*self.inputs,**self.kw)["applied"])
        record=h.signed_applied_receipt(*self.inputs,**self.kw);p=record["payload"]
        e,_,b=self.new.validate()
        self.new.crypto.verify(e["roles"][self.node]["key"],h.applied_signature_input(p),record["signature"])
        self.assertEqual((p["node"],p["new_binding"],p["selector_approval_sha256"],p["new_pin_sha256"]),
                         (self.node,b,a.digest(self.kw["selector_approval"]),self.cmp["new_pin_sha256"]))
        self.assertEqual(p["sequence"],result["sequence"])
        self.assertEqual(p["location_sha256"],self.receipts[self.node]["payload"]["location_sha256"])
        self.assertEqual({n:support.native_hashes(self.files[n]) for n in r.NODES},self.before)
        self.verify_durable_after_writes(record)

    def test_mismatched_pins_wrong_scope_legacy_fence_and_runtime_refusal(self):
        prior=self.creds.call_count;p=self.files[self.node];before=p["peer"].read_bytes()
        altered=deepcopy(self.inputs);altered[1]["bootstrap_sha256"]=fx.digest("different launcher")
        # New boot-grant does not commit the selector bootstrap digest; the
        # separate owner pin signature MUST reject this before credentials.
        with self.assertRaisesRegex(ValueError,"selector_pin_mismatch"):h.apply(*altered,**self.kw)
        self.assertEqual(self.creds.call_count,prior)
        bad=deepcopy(self.kw);bad["selector_approval"]["signature"]=bad["approval"]["signature"]
        with self.assertRaises(ValueError):h.apply(*self.inputs,**bad)
        self.assertEqual(self.creds.call_count,prior)
        with mock.patch.object(h.preparation,"_admin_session",return_value=True),self.assertRaisesRegex(ValueError,"runtime_identity"):
            h.capture(*self.inputs,request=self.request)
        marker=Path(self.m.config["legacy"]["freeze"]);saved=marker.read_bytes()
        marker.write_bytes(b"modified disposable retirement block")
        try:
            with self.assertRaises(ValueError):h.apply(*self.inputs,**self.kw)
        finally:marker.write_bytes(saved)
        self.assertEqual(p["peer"].read_bytes(),before)
        self.assertEqual({n:support.native_hashes(self.files[n]) for n in r.NODES},self.before)

    def verify_durable_after_writes(self,record):
        # Remote OS host is represented by its real signed core application;
        # its exact completion envelope is signed with the remote disposable
        # identity. This does not simulate a real deployment on a second OS.
        remote=self.other;q=self.files[remote]
        g=self.new.boot_grant["payload"]
        with r.ColdReleaseNode(self.profile,node=remote,data=q["data"],floor=q["floor"],witness=q["witness"],
                ledger=q["peer"],ledger_floor=q["peerfloor"],config_sha256=self.g["config_sha256"][remote],
                evidence_sha256=self.g["evidence_sha256"][remote],signer=self.signer(remote),fence_check=lambda:None,
                old_release_sha256=self.m.old_pin["release_sha256"],new_release_sha256=self.m.new_pin["release_sha256"],
                new_config_sha256=g["config_sha256"][remote],new_evidence_sha256=g["evidence_sha256"][remote]) as source:
            out=source.apply(self.new,self.receipts,self.request,self.kw["approval"])
        rp=deepcopy(record["payload"])
        rp.update(node=remote,sequence=out["sequence"],applied_ms=f._now(),
                  location_sha256=self.receipts[remote]["payload"]["location_sha256"],
                  **self.kw["selector_approval"]["payload"]["nodes"][remote])
        records={self.node:record,remote:{"payload":rp,"signature":self.signer(remote)(h.applied_signature_input(rp))}}
        before=h.verify_applied_pair(self.profile,self.new,**self.kw,applied_receipts=records)
        self.assertTrue(before["historical_completion_verified"]);self.assertFalse(before["startup_allowed"])
        bad=deepcopy(records);bp=bad[remote]["payload"];bp["sequence"]+=1
        bad[remote]["signature"]=self.signer(remote)(h.applied_signature_input(bp))
        with self.assertRaisesRegex(ValueError,"applied_binding"):
            h.verify_applied_pair(self.profile,self.new,**self.kw,applied_receipts=bad)
        bad=deepcopy(records);bp=bad[remote]["payload"];bp["applied_ms"]=f._now()+100000
        bad[remote]["signature"]=self.signer(remote)(h.applied_signature_input(bp))
        with self.assertRaisesRegex(ValueError,"applied_future"):
            h.verify_applied_pair(self.profile,self.new,**self.kw,applied_receipts=bad)
        with self.assertRaises(ValueError):h.verify_applied_pair(self.profile,self.new,**self.kw,applied_receipts={self.node:record})
        files=self.files[self.node]
        witness=ComponentExternalWitness(files["witness"],self.pair)
        with ph._ServiceLease(files["data"].parent) as lease:
            store=ph.WitnessBoundStore(files["data"],files["floor"],pair=self.pair,node=self.node,witness=witness)
            self.addCleanup(store.close)
            ledger=f.FormalPeerLedger.open(files["peer"],files["peerfloor"],profile=self.new,node=self.node)
            runtime=dict(node=self.node,store=store,witness=witness,ledger=ledger,lease=lease,
                         actual_old_pin_sha256=self.cmp["old_pin_sha256"],actual_new_pin_sha256=self.cmp["new_pin_sha256"],
                         applied_receipts=records,**self.kw)
            check=lambda **overrides:h.verify_runtime_local(self.profile,self.new,**{**runtime,**overrides})
            self.assertTrue(check()["activation_ready"])
            with self.assertRaisesRegex(ValueError,"pin_mismatch"):check(actual_new_pin_sha256=fx.digest("wrong"))
            # The real current native can advance: this is not a re-run of
            # first-apply/cold comparison.
            store.append_turn(fx.uid(),"synthetic ordinary after release","ok",
                              context=store.freeze([],mode="normal"),mode="normal")
            self.assertTrue(check()["activation_ready"])
            later=max(x["payload"]["observed_ms"] for x in self.receipts.values())+r.MAX_AGE+1
            # Test-only clock simulation: live apply expired, historical
            # completion remains provable while the actual grant still lives.
            with mock.patch.object(f,"_now",return_value=later):
                with self.assertRaises(ValueError):r.authorized(self.profile,self.new,self.receipts,self.request,self.kw["approval"])
                self.assertTrue(check()["activation_ready"])
            with mock.patch.object(f,"_now",return_value=g["until_ms"]+1),self.assertRaises(ValueError):check()
            store.close()
        with self.assertRaisesRegex(ValueError,"lease_unavailable"):check()
