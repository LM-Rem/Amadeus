"""Actual enrolled fixture, old expired grants, new certificate pins and native
high-water evidence. Only temporary data/encrypted credentials and loopback TLS.
"""
from contextlib import redirect_stdout,closing
from copy import deepcopy
from hashlib import sha256
from io import StringIO
from pathlib import Path
from threading import Thread
from unittest import TestCase,mock
from uuid import uuid4
import json,os,sqlite3

from amadeus import web_component_formal_renewal320 as r,web_component_formal_dual as f,web_component_formal_activation as a
from amadeus import web_component_dual_witness as dual
from amadeus.web_component_persistent_host import WitnessBoundStore,_ServiceLease
from amadeus.web_component_external_witness import ComponentExternalWitness
from amadeus.p9_pilot import certificate_id
from tools import component_owner_identity280 as ids,component_forward_renewal320 as cli,component_personal_recovery315 as recovery
from tools import component_identity_workflow295 as wf
from tests import test_web_component_formal_dual280 as fx
from research.clients.web_tls_fixture import make_test_pair

def uid():return str(uuid4())
def native_hashes(paths):
    return {k:sha256(paths[k].read_bytes()).hexdigest() for k in ("data","floor","witness")}

class Renewal320(TestCase):
    setUpClass=classmethod(fx.FormalDual280.setUpClass.__func__)
    def setUp(self):
        fx.FormalDual280.setUp(self)
        # Formal installed files require private mode; older #280 fixture
        # created native SQLite files under private directories with umask.
        for values in self.files.values():
            for p in values.values():
                if p.is_file():p.chmod(0o600)
    sign=fx.FormalDual280.sign
    fence=fx.FormalDual280.fence
    boot=fx.FormalDual280.boot
    serve_peer=fx.FormalDual280.serve

    def signer(self,n):
        return ids.EncryptedIdentitySigner(self.base/n,n,self.ids[n]["public_key"],self.crypto,lambda:self.secret)
    def sign_profile(self,e,g):
        # Actual enrolled root and owner signing path, no new identity.
        opts=dict(trusted_root=self.base/"root"/"public.json",root_pin=self.anchor.pinned_sha256)
        en=ids.sign_proposal("enrollment",e,self.base/"root",self.crypto,lambda:self.secret,
                            ids.preview("enrollment",e)["confirm_sha256"],**opts)
        p={**deepcopy(g),"enrollment":a.digest(en)}
        grant=ids.sign_proposal("boot-grant",p,self.base/"owner",self.crypto,lambda:self.secret,
                           ids.preview("boot-grant",p)["confirm_sha256"],enrollment=en,**opts)
        return f.FormalDualProfile(self.anchor,en,grant,self.crypto)
    def cold_node(self,node):
        d=self.files[node]
        return r.ColdRenewalNode(self.profile,node=node,data=d["data"],floor=d["floor"],witness=d["witness"],
             ledger=d["peer"],ledger_floor=d["peerfloor"],config_sha256=self.g["config_sha256"][node],
             evidence_sha256=self.g["evidence_sha256"][node],signer=self.signer(node),fence_check=lambda:self.fence(node))
    def stopped(self,srv):
        srv.shutdown();srv.server_close()
        for n in ("pc","cloud"):
            self.gates[n].close();self.stores[n].close()
            # Already existing service lease inode in the synthetic prior
            # installed slot, just like actual #282. No new state provisioning.
            with _ServiceLease(self.files[n]["data"].parent):pass
    def sync(self,source,destination):
        s,d=self.stores[source],self.stores[destination];after=d.stats(mode="normal")["received"]
        while rows:=s.export(after,mode="normal"):
            d.ingest(rows,authenticated_peer=source,mode="normal");after+=len(rows)
    def capture(self):
        req=uid();receipts={}
        for n in ("pc","cloud"):
            with self.cold_node(n) as cold:receipts[n]=cold.capture(req)
        return req,receipts
    def new_profile(self,receipts,*,rotate=False,initial=None):
        now=f._now();e=deepcopy(self.e)
        e.update(from_ms=now-1000,until_ms=now+7_200_000,
                 initial=deepcopy(initial if initial is not None else {n:x["payload"]["native"] for n,x in receipts.items()}))
        if rotate:
            self.new_lanes={}
            for n in ("pc","cloud"):
                folder=self.t/("rotated-"+n);folder.mkdir(mode=0o700)
                self.new_lanes[n]=make_test_pair(folder,openssl=str(self.crypto.path));srv,client=self.new_lanes[n]
                e["lanes"][n]={"ca_pin":certificate_id(srv["ca"]),"server_pin":certificate_id(srv["cert"]),"client_pin":certificate_id(client["cert"])}
        else:self.new_lanes=self.lanes
        g={**deepcopy(self.g),"approval":uid(),"from_ms":now-1000,"until_ms":max(now+3_600_000,self.g["until_ms"]+1),
            "config_sha256":{n:fx.digest("renewed config "+n) for n in ("pc","cloud")},
            "evidence_sha256":{n:fx.digest("renewed evidence "+n) for n in ("pc","cloud")}}
        e["until_ms"]=max(e["until_ms"],g["until_ms"])
        return self.sign_profile(e,g)
    def approval(self,new,req,receipts):
        p=r.review(self.profile,new,receipts,req)
        return r.sign_owner(self.profile,new,receipts,req,self.signer("owner"),confirmed_digest=a.digest(p))
    def apply(self,node,new,req,receipts,approved,**kw):
        _,g,_=new.validate()
        with self.cold_node(node) as cold:
            return cold.apply(new,receipts,req,approved,new_config_sha256=kw.get("new_config_sha256",g["config_sha256"][node]),
                              new_evidence_sha256=g["evidence_sha256"][node])
    def open_gate(self,n,profile):
        files=self.files[n];w=ComponentExternalWitness(files["witness"],self.pair)
        s=WitnessBoundStore(files["data"],files["floor"],pair=self.pair,node=n,witness=w);self.addCleanup(s.close)
        e,g,b=profile.validate()
        ledger=f.FormalPeerLedger.open(files["peer"],files["peerfloor"],profile=profile,node=n)
        gate=f.FormalDualGate(s,w,ledger,profile,node_config_sha256=g["config_sha256"][n],
                             prepared_evidence_sha256=g["evidence_sha256"][n],signer=self.signer(n),fence_check=lambda:self.fence(n))
        self.addCleanup(gate.close);return gate

    def test_expired_old_rotated_tls_persisted_withdrawals_and_forward_resume(self):
        # Establish the old signed profile and original peer ledgers at a
        # historical instant, while real TLS fixture uses real system time.
        past=f._now()-86400000
        with mock.patch.object(f,"_now",return_value=past):
            self.e.update(from_ms=past-10000,until_ms=past+7200000)
            self.g.update(from_ms=past-1000,until_ms=past+3600000)
            self.profile=self.sign_profile(self.e,self.g)
            self.en=self.profile.enrollment;self.grant=self.profile.boot_grant;self.g=self.grant["payload"]
            pc=self.boot("pc");cl=self.boot("cloud");srv=self.serve_peer("cloud")
            pc.reconcile(srv.server_port,self.lanes["cloud"][1])
            # Writes and withdrawal happen AFTER original initial baseline.
            keep=uid()
            with cl.admitted():
                cl.store.append_turn(keep,"RENEWAL-SYNTHETIC-KEEP","kept",context=cl.store.freeze([],mode="normal"),mode="normal")
                cl.store.withdraw(uid(),"turn",self.op,mode="normal")
            self.sync("cloud","pc");pc.reconcile(srv.server_port,self.lanes["cloud"][1])
            original={n:self.ledgers[n].report() for n in ("pc","cloud")}
            self.assertTrue(all(x["sequence"]>0 for x in original.values()))
        with self.assertRaisesRegex(ValueError,"expired"):self.profile.validate()
        self.assertEqual(r.historical(self.profile)[2],original["pc"]["binding"])
        self.stopped(srv)
        before={n:native_hashes(self.files[n]) for n in ("pc","cloud")}
        before_ledger={n:{k:self.files[n][k].read_bytes() for k in ("peer","peerfloor")} for n in ("pc","cloud")}
        req,receipts=self.capture()
        for n in receipts:
            self.assertEqual(receipts[n]["payload"]["ledger"],original[n])
            self.assertEqual(before_ledger[n],{k:self.files[n][k].read_bytes() for k in ("peer","peerfloor")})
            self.assertNotIn("RENEWAL-SYNTHETIC-KEEP",a._json(receipts[n]))
        new=self.new_profile(receipts,rotate=True);approved=self.approval(new,req,receipts)
        changed=deepcopy(receipts);changed["pc"]["payload"]["ledger"]["sequence"]+=1
        with self.assertRaises(ValueError):r.review(self.profile,new,changed,req)
        # Validly signed higher retained peer proof must still win against
        # a mutually settled-looking older current pair. Simulates the
        # other machine remembering a state beyond a restored snapshot.
        higher=deepcopy(receipts);hp=higher["pc"]["payload"];h=hp["ledger"]["retained"]
        h["revision"]+=1;h["head"]+=1;h["stamp"]=fx.digest("synthetic later witness")
        higher["pc"]["signature"]=self.signer("pc")(r._signature_input("pc",hp))
        with self.assertRaisesRegex(ValueError,"peer_rollback"):r.review(self.profile,new,higher,req)
        # Even valid node signatures cannot elect a divergent native pair.
        divergent=deepcopy(receipts);dp=divergent["pc"]["payload"];ns=dp["native"]
        ns["revision"]+=1;ns["head"]+=1;ns["stamp"]=fx.digest("synthetic unsynced PC")
        divergent["pc"]["signature"]=self.signer("pc")(r._signature_input("pc",dp))
        with self.assertRaisesRegex(ValueError,"settled_initial"):r.review(self.profile,new,divergent,req)
        with self.assertRaises(ValueError):r.review(self.profile,new,receipts,uid())
        with self.assertRaises(ValueError):r.sign_owner(self.profile,new,receipts,req,self.signer("owner"),confirmed_digest="0"*64)
        bad=deepcopy(approved);bad["payload"]["until_ms"]+=1
        with self.assertRaises(ValueError):self.apply("pc",new,req,receipts,bad)
        # A freshly signed EMPTY/initial-old profile cannot lower the new
        # baseline or discard currently retained withdrawal proofs.
        bad_initial=self.sign_profile({**deepcopy(new.enrollment["payload"]),"initial":deepcopy(self.e["initial"])},new.boot_grant["payload"])
        with self.assertRaisesRegex(ValueError,"settled_initial"):r.review(self.profile,bad_initial,receipts,req)
        e={**deepcopy(new.enrollment["payload"]),"epoch":uid()}
        g={**deepcopy(new.boot_grant["payload"]),"epoch":e["epoch"]}
        other_epoch=self.sign_profile(e,g)
        with self.assertRaisesRegex(ValueError,"identity_change"):r.review(self.profile,other_epoch,receipts,req)
        with self.assertRaisesRegex(ValueError,"new_installed_binding"):
            self.apply("pc",new,req,receipts,approved,new_config_sha256="0"*64)
        with _ServiceLease(self.files["pc"]["data"].parent),self.assertRaises((OSError,ValueError)):
            with self.cold_node("pc"):pass
        # Stage one node only, never permit use until the peer's own original
        # floor also transitions. Exact retry is forward-only no-op.
        out=self.apply("pc",new,req,receipts,approved);self.assertTrue(out["changed"]);self.assertFalse(out["startup_allowed"])
        self.assertEqual(out["sequence"],original["pc"]["sequence"]+1)
        self.assertFalse(self.apply("pc",new,req,receipts,approved)["changed"])
        newpc=self.open_gate("pc",new)
        with self.assertRaisesRegex(ValueError,"cold_peer"):newpc.require_ready()
        with mock.patch.object(f,"_now",return_value=past),self.assertRaisesRegex(ValueError,"floor_binding"):
            f.FormalPeerLedger.open(self.files["pc"]["peer"],self.files["pc"]["peerfloor"],profile=self.profile,node="pc")
        with self.assertRaisesRegex(ValueError,"floor_binding"):
            f.FormalPeerLedger.open(self.files["cloud"]["peer"],self.files["cloud"]["peerfloor"],profile=new,node="cloud")
        newpc.close();newpc.store.close()
        out=self.apply("cloud",new,req,receipts,approved);self.assertTrue(out["changed"]);self.assertFalse(out["external_channels_authorized"])
        self.assertEqual(out["sequence"],original["cloud"]["sequence"]+1)
        # Only the same original ledger and its floor have changed. Actual
        # native events/source/witness bytes are identical until new writes.
        for n in ("pc","cloud"):self.assertEqual(native_hashes(self.files[n]),before[n])
        pc=self.open_gate("pc",new);cl=self.open_gate("cloud",new)
        with self.assertRaisesRegex(ValueError,"tls_pin"):pc._lane(self.lanes["cloud"][1],server=False)
        listener=cl.listener(self.new_lanes["cloud"][0]);thread=Thread(target=listener.serve_forever,kwargs={"poll_interval":.02},daemon=True);thread.start()
        self.addCleanup(listener.server_close);self.addCleanup(thread.join,3);self.addCleanup(listener.shutdown)
        pc.reconcile(listener.server_port,self.new_lanes["cloud"][1])
        for gate in (pc,cl):
            gate.require_ready()
            self.assertTrue(gate.local()["dead"] and gate.local()["denied"])
            refs=gate.store.references("user",mode="normal")[1]
            self.assertEqual([x.operation for x in refs],[keep])
            self.assertEqual(gate.store.read(refs[0],mode="normal"),"RENEWAL-SYNTHETIC-KEEP")
        with pc.admitted():pc.store.append_turn(uid(),"new synthetic ordinary","accepted",context=pc.store.freeze([],mode="normal"),mode="normal")
        pc.close();pc.store.close();cl.close();cl.store.close();listener.shutdown()
        # Old signed renewal receipt cannot rebind after any new native write.
        with self.assertRaisesRegex(ValueError,"cold_capture_drift"):self.apply("pc",new,req,receipts,approved)

    def test_unsynced_torn_floor_missing_no_empty_or_old_replay(self):
        pc=self.boot("pc");cl=self.boot("cloud");srv=self.serve_peer("cloud");pc.reconcile(srv.server_port,self.lanes["cloud"][1])
        self.stopped(srv);req,receipts=self.capture();new=self.new_profile(receipts);approved=self.approval(new,req,receipts)
        # Successful CLI metadata-only inspect, real enrolled owner sign with
        # same #315 single hidden recovery password, never a DB path.
        documents={"old-enrollment":self.profile.enrollment,"old-boot-grant":self.profile.boot_grant,
                   "new-enrollment":new.enrollment,"new-boot-grant":new.boot_grant,
                   "pc-receipt":receipts["pc"],"cloud-receipt":receipts["cloud"]}
        args=["--root-public",str(self.base/"root"/"public.json"),"--root-pin",self.anchor.pinned_sha256,"--openssl",str(self.crypto.path),
              "--openssl-sha256",self.crypto.sha,"--request",req]
        for name,value in documents.items():
            path=self.t/(name+".json");fx.put(path,value);args+=["--"+name,str(path)]
        with redirect_stdout(StringIO()) as log:self.assertEqual(cli.main(["inspect",*args]),0)
        review=json.loads(log.getvalue());self.assertFalse(review["startup_allowed"])
        # Existing synthetic root/owner keys; exact #315 control marker,
        # Windows fixture ACL read check may not satisfy real control root.
        mark=self.base/recovery.MARK
        if not mark.exists():fx.put(mark,recovery._receipt(self.base,{n:self.ids[n] for n in ("root","owner")}))
        dst=self.t/"approval"
        extra=["--recovery-control",str(self.base),"--confirm-sha256",review["confirm_sha256"],"--out-new",str(dst)]
        with mock.patch.object(wf,"protect") if os.name=="nt" else mock.patch.object(wf,"protect",wraps=wf.protect):
            with mock.patch.object(ids,"_ask",return_value=self.secret) as ask,redirect_stdout(StringIO()):
                self.assertEqual(cli.main(["sign",*args,*extra]),0);self.assertEqual(ask.call_count,1)
        self.assertEqual(r.authorized(self.profile,new,receipts,req,ids._read(dst)),review["proposal"])
        # Fence unavailable and torn copy must never get a signed receipt or
        # rewrite one member to match another.
        self.bad["pc"]=True
        with self.assertRaisesRegex(ValueError,"fence_lost"):
            with self.cold_node("pc"):pass
        self.bad["pc"]=False
        floor=self.files["pc"]["peerfloor"];main=self.files["pc"]["peer"];before=main.read_bytes()
        with closing(sqlite3.connect(floor)) as db,db:
            doc=deepcopy(receipts["pc"]["payload"]["ledger"]);doc["sequence"]+=1
            db.execute("UPDATE state SET doc=? WHERE one=1",(a._json(doc),))
        torn=floor.read_bytes()
        with self.assertRaisesRegex(ValueError,"floor_mismatch"):self.apply("pc",new,req,receipts,approved)
        self.assertEqual(main.read_bytes(),before);self.assertEqual(floor.read_bytes(),torn)
        # Missing floor stays missing; no provisioning during renewal.
        floor.unlink()
        with self.assertRaises(ValueError):
            with self.cold_node("pc"):pass
        self.assertFalse(floor.exists())
        # Cloud has not migrated; changing its actual native state makes
        # old approval unusable even though both its ledger copies match.
        files=self.files["cloud"];before=files["peer"].read_bytes()
        with _ServiceLease(files["data"].parent):
            w=ComponentExternalWitness(files["witness"],self.pair)
            s=WitnessBoundStore(files["data"],files["floor"],pair=self.pair,node="cloud",witness=w)
            try:s.append_turn(uid(),"unsynced synthetic new event","ack",context=s.freeze([],mode="normal"),mode="normal")
            finally:s.close()
        with self.assertRaisesRegex(ValueError,"cold_capture_drift"):self.apply("cloud",new,req,receipts,approved)
        self.assertEqual(files["peer"].read_bytes(),before)