"""Only disposable native stores, test identities and loopback mTLS."""
from contextlib import closing
from copy import deepcopy
from threading import Thread
from unittest import TestCase,mock
import os,sqlite3

from amadeus import web_component_formal_release_transition332 as r
from amadeus import web_component_formal_renewal320 as renewal
from amadeus import web_component_formal_activation as a
from amadeus import web_component_formal_dual as f
from amadeus.web_component_persistent_host import WitnessBoundStore,_ServiceLease
from amadeus.web_component_external_witness import ComponentExternalWitness
from tests import test_web_component_formal_renewal320 as support
from tests import test_web_component_formal_dual280 as fx


class ReleaseTransition332(TestCase):
    # Share disposable test fixtures, not the inherited renewal test methods.
    setUpClass=classmethod(fx.FormalDual280.setUpClass.__func__)
    setUp=support.Renewal320.setUp
    sign=fx.FormalDual280.sign
    fence=fx.FormalDual280.fence
    boot=fx.FormalDual280.boot
    serve=fx.FormalDual280.serve
    signer=support.Renewal320.signer
    stopped=support.Renewal320.stopped
    sync=support.Renewal320.sync
    sign_profile=support.Renewal320.sign_profile
    open_gate=support.Renewal320.open_gate
    old_release=fx.digest("old immutable source")
    new_release=fx.digest("new immutable source")
    cfg={n:fx.digest("new config "+n) for n in r.NODES}
    ev={n:fx.digest("new evidence "+n) for n in r.NODES}

    def cold(self,n,**overrides):
        p=self.files[n];_,g,_=self.profile.validate()
        options=dict(old_release_sha256=self.old_release,new_release_sha256=self.new_release,
            new_config_sha256=self.cfg[n],new_evidence_sha256=self.ev[n],
            node=n,data=p["data"],floor=p["floor"],witness=p["witness"],ledger=p["peer"],ledger_floor=p["peerfloor"],
            config_sha256=g["config_sha256"][n],evidence_sha256=g["evidence_sha256"][n],
            signer=self.signer(n),fence_check=lambda:self.fence(n))
        return r.ColdReleaseNode(self.profile,**{**options,**overrides})

    def setup_cold(self,*,new_native=False):
        pc=self.boot("pc");cl=self.boot("cloud");srv=self.serve("cloud")
        pc.reconcile(srv.server_port,self.lanes["cloud"][1])
        if new_native:
            self.keep=fx.uid()
            with cl.admitted():
                cl.store.append_turn(self.keep,"RELEASE-SYNTHETIC-KEEP","kept",
                                    context=cl.store.freeze([],mode="normal"),mode="normal")
                cl.store.withdraw(fx.uid(),"turn",self.op,mode="normal")
            self.sync("cloud","pc");pc.reconcile(srv.server_port,self.lanes["cloud"][1])
        # #331 case: already exchanged authenticated peer metadata. Read each
        # actual sequence rather than assuming it stayed at its initial value.
        self.original={n:self.ledgers[n].report() for n in r.NODES}
        if new_native:self.assertTrue(all(q["sequence"]>0 for q in self.original.values()))
        self.stopped(srv)
        self.before={n:support.native_hashes(self.files[n]) for n in r.NODES}
        self.file_ids={n:tuple((p.stat().st_dev,p.stat().st_ino) for p in self.files[n].values()) for n in r.NODES}
        self.request=fx.uid();self.receipts={}
        for n in r.NODES:
            with self.cold(n) as node:self.receipts[n]=node.capture(self.request)
            self.assertEqual(self.receipts[n]["payload"]["ledger"],self.original[n])
            self.assertNotIn("RELEASE-SYNTHETIC-KEEP",a._json(self.receipts[n]))
        e,g,_=self.profile.validate()
        state={n:self.receipts[n]["payload"]["native"] for n in r.NODES}
        grant={**deepcopy(g),"approval":fx.uid(),"config_sha256":self.cfg,"evidence_sha256":self.ev}
        if new_native:
            self.new=self.sign_profile({**deepcopy(e),"initial":state},grant)
        else:
            self.assertEqual(e["initial"],state)
            signed=self.sign("boot-grant",grant)
            self.new=f.FormalDualProfile(self.anchor,self.profile.enrollment,signed,self.crypto)
            self.assertEqual(self.new.enrollment,self.profile.enrollment)
        self.proposal=r.review(self.profile,self.new,self.receipts,self.request)
        self.approved=r.sign_owner(self.profile,self.new,self.receipts,self.request,
                                   self.signer("owner"),confirmed_digest=a.digest(self.proposal))

    def apply(self,n,*,approval=None,**overrides):
        with self.cold(n,**overrides) as node:
            return node.apply(self.new,self.receipts,self.request,
                              self.approved if approval is None else approval)

    def unchanged_native(self,n):
        self.assertEqual(support.native_hashes(self.files[n]),self.before[n])
        self.assertEqual(tuple((p.stat().st_dev,p.stat().st_ino) for p in self.files[n].values()),self.file_ids[n])

    def new_ready(self):
        pc=self.open_gate("pc",self.new);cl=self.open_gate("cloud",self.new)
        srv=cl.listener(self.lanes["cloud"][0]);th=Thread(target=srv.serve_forever,kwargs={"poll_interval":.02},daemon=True);th.start()
        self.addCleanup(srv.server_close);self.addCleanup(th.join,3);self.addCleanup(srv.shutdown)
        pc.reconcile(srv.server_port,self.lanes["cloud"][1])
        for gate in (pc,cl):
            gate.require_ready();self.assertFalse(gate.status()["external_channels_authorized"])
        return pc,cl,srv

    def test_same_root_enrollment_original_tls_forward_cas_and_real_reconnect(self):
        self.setup_cold()
        for n in ("pc","cloud"):
            old_path=self.files[n];prior=self.original[n]["sequence"]
            result=self.apply(n)
            self.assertTrue(result["changed"]);self.assertEqual(result["sequence"],prior+1)
            self.assertFalse(result["startup_allowed"]);self.assertFalse(result["external_channels_authorized"])
            self.assertFalse(self.apply(n)["changed"]);self.unchanged_native(n)
            with self.assertRaisesRegex(ValueError,"floor_binding"):
                f.FormalPeerLedger.open(old_path["peer"],old_path["peerfloor"],profile=self.profile,node=n)
            if n=="pc":
                cl=self.files["cloud"]
                with self.assertRaisesRegex(ValueError,"floor_binding"):
                    f.FormalPeerLedger.open(cl["peer"],cl["peerfloor"],profile=self.new,node="cloud")
                newpc=self.open_gate("pc",self.new)
                with self.assertRaisesRegex(ValueError,"cold_peer"):newpc.require_ready()
                newpc.close();newpc.store.close()
        pc,cl,_=self.new_ready()
        for gate in (pc,cl):
            refs=gate.store.references("user",mode="normal")[1]
            self.assertEqual([x.operation for x in refs],[self.op])
        ng=self.new.boot_grant["payload"];og=self.profile.boot_grant["payload"]
        self.assertEqual((ng["from_ms"],ng["until_ms"]),(og["from_ms"],og["until_ms"]))

    def test_current_initial_after_withdrawal_and_replay_no_rollback(self):
        self.setup_cold(new_native=True)
        self.assertNotEqual(self.new.enrollment,self.profile.enrollment)
        e,g,_=self.new.validate();old=self.profile.enrollment["payload"]
        self.assertEqual({k:v for k,v in e.items() if k!="initial"},
                         {k:v for k,v in old.items() if k!="initial"})
        # Validly signed old initial still cannot discard the actual current
        # settled withdrawal set. New boot-grant alone is insufficient.
        stale=self.sign_profile(old,g)
        with self.assertRaisesRegex(ValueError,"settled_initial"):r.review(self.profile,stale,self.receipts,self.request)
        for n in r.NODES:self.apply(n);self.unchanged_native(n)
        pc,cl,srv=self.new_ready()
        for gate in (pc,cl):
            self.assertTrue(gate.local()["dead"] and gate.local()["denied"])
            refs=gate.store.references("user",mode="normal")[1]
            self.assertEqual([x.operation for x in refs],[self.keep])
        with pc.admitted():pc.store.append_turn(fx.uid(),"post-transition synthetic","ok",
                                                context=pc.store.freeze([],mode="normal"),mode="normal")
        srv.shutdown();pc.close();pc.store.close();cl.close();cl.store.close()
        with self.assertRaisesRegex(ValueError,"cold_capture_drift"):self.apply("pc")

    def test_scope_replay_torn_floor_lease_expiry_and_wrong_candidate_denied(self):
        self.setup_cold()
        e,g,_=self.new.validate();oe,og,_=self.profile.validate();receipts=self.receipts
        def reject(new,rs=receipts,request=None,regex="release_transition"):
            with self.assertRaisesRegex(ValueError,regex):r.review(self.profile,new,rs,request or self.request)
        reject(self.new,request=fx.uid())
        reject(self.profile,regex="distinct_grant")
        with self.assertRaises(ValueError):renewal.review(self.profile,self.new,receipts,self.request)
        # Wrong domain owner approval even with a genuine registered key.
        cross={"payload":self.proposal,"signature":self.signer("owner")(renewal._signature_input("owner",self.proposal))}
        with self.assertRaises(ValueError):self.apply("pc",approval=cross)
        with self.assertRaisesRegex(ValueError,"owner_confirmation"):
            r.sign_owner(self.profile,self.new,receipts,self.request,self.signer("owner"),confirmed_digest="0"*64)
        with self.assertRaisesRegex(ValueError,"new_installed_binding"):self.apply("cloud",new_release_sha256=fx.digest("other"))
        with self.assertRaisesRegex(ValueError,"new_installed_binding"):self.apply("cloud",new_config_sha256=fx.digest("other"))
        wrong=deepcopy(receipts);wrong["pc"]["payload"]["ledger"]["sequence"]+=1
        with self.assertRaises(ValueError):r.review(self.profile,self.new,wrong,self.request)
        mismatched=deepcopy(receipts);p=mismatched["pc"]["payload"];p["releases"]["new"]=fx.digest("other")
        mismatched["pc"]["signature"]=self.signer("pc")(r._signature_input("pc",p))
        reject(self.new,mismatched,regex="release_disagrees")
        higher=deepcopy(receipts);p=higher["pc"]["payload"];q=p["ledger"]["retained"]
        q["head"]+=1;q["revision"]+=1;q["stamp"]=fx.digest("ahead")
        higher["pc"]["signature"]=self.signer("pc")(r._signature_input("pc",p))
        reject(self.new,higher,regex="peer_rollback")
        # Signed extended deadline and changed epoch must not masquerade as a
        # pure release change. Neither is authorized by an update approval.
        extended=self.sign_profile({**deepcopy(e),"until_ms":e["until_ms"]+1000},
                                   {**deepcopy(g),"until_ms":g["until_ms"]+1000})
        reject(extended,regex="enrollment_scope")
        moved=fx.uid()
        reject(self.sign_profile({**deepcopy(e),"epoch":moved},{**deepcopy(g),"epoch":moved}),regex="enrollment_scope")
        shortened=self.sign_profile(e,{**deepcopy(g),"until_ms":g["until_ms"]-500})
        reject(shortened,regex="grant_scope")
        future=f._now()+10000
        stale=deepcopy(receipts);p=stale["pc"]["payload"];p["observed_ms"]=future
        stale["pc"]["signature"]=self.signer("pc")(r._signature_input("pc",p))
        reject(self.new,stale,regex="receipt_expired")
        with self.assertRaises(ValueError):
            r.review(self.profile,self.new,receipts,self.request,now_ms=og["until_ms"]+1)
        with _ServiceLease(self.files["pc"]["data"].parent),self.assertRaises((OSError,ValueError)):
            with self.cold("pc"):pass
        self.bad["pc"]=True
        with self.assertRaisesRegex(ValueError,"fence_lost"):self.apply("pc")
        self.bad["pc"]=False
        # Corrupt one copy only. Never repair the mismatch by empty provision
        # or overwrite from the other copy.
        floor=self.files["pc"]["peerfloor"];main=self.files["pc"]["peer"];before=main.read_bytes()
        with closing(sqlite3.connect(floor)) as db,db:
            doc=deepcopy(receipts["pc"]["payload"]["ledger"]);doc["sequence"]+=1
            db.execute("UPDATE state SET doc=? WHERE one=1",(a._json(doc),))
        torn=floor.read_bytes()
        with self.assertRaisesRegex(ValueError,"floor_mismatch"):self.apply("pc")
        self.assertEqual(main.read_bytes(),before);self.assertEqual(floor.read_bytes(),torn)
        floor.unlink()
        with self.assertRaises(ValueError):
            with self.cold("pc"):pass
        self.assertFalse(floor.exists())
        # The other node is still the old unchanged pair. A new native event
        # invalidates its exact cold receipt; no ledger changes on refusal.
        p=self.files["cloud"];before=p["peer"].read_bytes()
        with _ServiceLease(p["data"].parent):
            w=ComponentExternalWitness(p["witness"],self.pair)
            s=WitnessBoundStore(p["data"],p["floor"],pair=self.pair,node="cloud",witness=w)
            try:s.append_turn(fx.uid(),"later synthetic","ok",context=s.freeze([],mode="normal"),mode="normal")
            finally:s.close()
        with self.assertRaisesRegex(ValueError,"cold_capture_drift"):self.apply("cloud")
        self.assertEqual(p["peer"].read_bytes(),before)
