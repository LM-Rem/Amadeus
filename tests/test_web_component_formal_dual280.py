"""Isolated actual native stores, enrolled test root, encrypted identities,
TLS sockets and precise owner grant. No production paths, costs or providers."""
from contextlib import ExitStack, redirect_stdout
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from unittest import TestCase, mock
from uuid import uuid4
from io import StringIO
import json,os,subprocess,sys,time,hashlib

from amadeus import web_component_formal_activation as a,web_component_formal_dual as f,web_component_dual_witness as dual
from amadeus.web_component_external_witness import ComponentExternalWitness
from amadeus.web_component_persistent_host import WitnessBoundStore
from amadeus.web_memory_component_store import ComponentStore
from amadeus.p9_pilot import certificate_id
from research.clients.web_tls_fixture import make_test_pair, _openssl_bin
from tools import component_owner_identity280 as ids
uid=lambda:str(uuid4())
def put(path,obj): ids._write_new(path,(a._json(obj)+"\n").encode("ascii"))
def digest(x):return hashlib.sha256(x.encode()).hexdigest()
class FormalDual280(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base=Path(cls.enterClassContext(TemporaryDirectory(prefix="amadeus-test280-key-"))).resolve()
        exe=Path(_openssl_bin()).resolve();cls.crypto=a.OpenSSLVerifier(exe,a._file_sha(exe))
        # Only temporary synthetic test identities are ever created.
        cls.secret="disposable-"+uid();cls.ids={n:ids.generate(cls.base/n,n,cls.crypto,cls.secret) for n in ids.ROLES}
        cls.lanes={}
        for n in a.NODES:
            td=cls.base/("tls-"+n);td.mkdir(mode=0o700);cls.lanes[n]=make_test_pair(td,openssl=str(exe))
    def setUp(self):
        self.t=Path(self.enterContext(TemporaryDirectory(prefix="amadeus-test280-data-"))).resolve()
        self.pair=uid();self.epoch=uid();self.stores={};self.witness={};self.ledgers={};self.gates={};self.bad={}
        self.files={};self.local={};self.lane_doc={};self.servers={}
        old={}
        for n in a.NODES:
            files={}
            for tag in ("data","floor","witness","peer","peerfloor"):
                folder=self.t/(n+"-"+tag);folder.mkdir(mode=0o700);files[tag]=folder/"node.db"
            self.files[n]=files;old[n]=ComponentStore.initialize(files["data"],files["floor"],pair=self.pair,node=n)
        self.op=uid()
        old["pc"].append_turn(self.op,"合成灯号 ZK-427","はい。｜收到。",context=old["pc"].freeze([],mode="normal"),mode="normal")
        old["cloud"].ingest(old["pc"].export(0,mode="normal"),authenticated_peer="pc",mode="normal")
        for n in a.NODES:
            self.witness[n]=ComponentExternalWitness.initialize(self.files[n]["witness"],tuple(old.values()))
        for n in a.NODES:
            old[n].close();p=self.files[n];w=self.witness[n]
            self.stores[n]=WitnessBoundStore(p["data"],p["floor"],pair=self.pair,node=n,witness=w);self.addCleanup(self.stores[n].close)
            self.local[n]=dual.native_snapshot(self.stores[n],w,self.epoch)
            server,client=self.lanes[n]
            self.lane_doc[n]={"ca_pin":certificate_id(server["ca"]),"server_pin":certificate_id(server["cert"]),"client_pin":certificate_id(client["cert"])}
        self.anchor=ids.installed_anchor(self.base/"root"/"public.json",self.ids["root"]["spki_sha256"])
        now=f._now()
        self.e={"format":f.FORMAT,"purpose":f.PURPOSE,"root":self.anchor.authority,"pair":self.pair,"epoch":self.epoch,
                "roles":{k:{v:self.ids[k][k2] for v,k2 in (("domain","domain"),("authority","authority"),("key","public_key"))} for k in ("owner","cloud","pc")},
                "lanes":self.lane_doc,"initial":self.local,"from_ms":now-10000,"until_ms":now+7200000}
        self.en=self.sign("enrollment",self.e)
        self.g={"format":f.FORMAT,"purpose":f.PURPOSE,"enrollment":a.digest(self.en),"pair":self.pair,"epoch":self.epoch,"approval":uid(),
                "scope":f.SCOPE,"risk_text":dual.RISK_STATEMENT,"config_sha256":{n:digest("config "+n) for n in a.NODES},
                "evidence_sha256":{n:digest("evidence "+n) for n in a.NODES},"from_ms":now-1000,"until_ms":now+3600000,
                "channels":[],"migration":False}
        self.grant=self.sign("boot-grant",self.g)
        self.profile=f.FormalDualProfile(self.anchor,self.en,self.grant,self.crypto)
    def sign(self,kind,p,confirm=None):
        return ids.sign_proposal(kind,p,self.base/("root" if kind=="enrollment" else "owner"),self.crypto,lambda:self.secret,
                    confirm or ids.preview(kind,p)["confirm_sha256"],trusted_root=self.base/"root"/"public.json",root_pin=self.ids["root"]["spki_sha256"],
                    enrollment=None if kind=="enrollment" else self.en)
    def fence(self,n):
        if self.bad.get(n):raise ValueError("retired_writer_fence_lost")
    def boot(self,n):
        p=self.files[n];w=self.witness[n];s=self.stores[n]
        kw={"profile":self.profile,"node":n}
        if n not in self.ledgers:
            self.ledgers[n]=f.FormalPeerLedger.provision(p["peer"],p["peerfloor"],store=s,witness=w,config_sha256=self.g["config_sha256"][n],
                        evidence_sha256=self.g["evidence_sha256"][n],fence_check=lambda:self.fence(n),**kw)
        else:self.ledgers[n]=f.FormalPeerLedger.open(p["peer"],p["peerfloor"],**kw)
        signer=ids.EncryptedIdentitySigner(self.base/n,n,self.ids[n]["public_key"],self.crypto,lambda:self.secret)
        gate=f.FormalDualGate(s,w,self.ledgers[n],self.profile,node_config_sha256=self.g["config_sha256"][n],
                       prepared_evidence_sha256=self.g["evidence_sha256"][n],signer=signer,fence_check=lambda:self.fence(n))
        self.gates[n]=gate;self.addCleanup(gate.close);return gate
    def serve(self,n):
        srv=self.gates[n].listener(self.lanes[n][0]);th=Thread(target=srv.serve_forever,kwargs={"poll_interval":.02},daemon=True);th.start()
        self.addCleanup(srv.server_close);self.addCleanup(th.join,3);self.addCleanup(srv.shutdown);return srv
    def test_cold_mtls_offline_fence_and_restart(self):
        pc=self.boot("pc");cl=self.boot("cloud")
        with self.assertRaisesRegex(ValueError,"cold_peer"):pc.require_ready()
        srv=self.serve("cloud");cfg=self.lanes["cloud"][1]
        pc.reconcile(srv.server_port,cfg);self.assertIsNone(pc.require_ready());self.assertIsNone(cl.require_ready())
        srv.shutdown()
        with pc.admitted():
            s=self.stores["pc"];s.append_turn(uid(),"合成离线","はい。",context=s.freeze([],mode="normal"),mode="normal")
        self.bad["pc"]=True
        with self.assertRaisesRegex(ValueError,"fence_lost"):pc.require_ready()
        self.bad["pc"]=False
        with self.assertRaisesRegex(ValueError,"cold_peer"):pc.require_ready()
        pc.close()
        with self.assertRaisesRegex(ValueError,"closed"):pc.require_ready()
        newer=self.boot("pc")
        with self.assertRaisesRegex(ValueError,"cold_peer"):newer.require_ready()
    def test_divergent_cold_full_signed_round_only_maintenance_then_resync(self):
        pc=self.boot("pc");cl=self.boot("cloud");srv=self.serve("cloud");cfg=self.lanes["cloud"][1]
        with self.assertRaisesRegex(ValueError,"fresh_maintenance"):pc.require_recovery_lane()
        pc.store.append_turn(uid(),"synthetic user","synthetic answer",context=pc.store.freeze([],mode="normal"),mode="normal")
        original=pc._call
        def lose_final(env,port,lane):
            if env["payload"]["kind"]=="confirm":raise OSError("fixture_link_lost")
            return original(env,port,lane)
        with mock.patch.object(pc,"_call",side_effect=lose_final),self.assertRaises(OSError):pc.reconcile(srv.server_port,cfg)
        for g in (pc,cl):
            with self.assertRaisesRegex(ValueError,"fresh_maintenance"):g.require_recovery_lane()
        with self.assertRaisesRegex(ValueError,"recovery_sync_required"):pc.reconcile(srv.server_port,cfg)
        for g in (pc,cl):
            self.assertIsNone(g.require_recovery_lane())
            with self.assertRaisesRegex(ValueError,"cold_peer"):g.require_ready()
        with mock.patch.object(f,"monotonic",return_value=pc._recovery[0]+1),self.assertRaisesRegex(ValueError,"fresh_maintenance"):
            pc.require_recovery_lane()
        with self.assertRaisesRegex(ValueError,"recovery_sync_required"):pc.reconcile(srv.server_port,cfg)
        with cl.recovery_admitted():
            s=cl.store;s.ingest(pc.store.export(s.stats(mode="normal")["received"],mode="normal"),authenticated_peer="pc",mode="normal")
        pc.reconcile(srv.server_port,cfg)
        self.assertIsNone(pc.require_ready());self.assertIsNone(cl.require_ready())
        self.bad["cloud"]=True
        with self.assertRaisesRegex(ValueError,"fence_lost"):cl.require_recovery_lane()
        self.bad["cloud"]=False
        with self.assertRaisesRegex(ValueError,"fresh_maintenance"):cl.require_recovery_lane()

    def test_recovery_watermark_and_withdrawal_no_external_channels(self):
        pc=self.boot("pc");cl=self.boot("cloud");srv=self.serve("cloud");cfg=self.lanes["cloud"][1]
        pc.reconcile(srv.server_port,cfg)
        with pc.admitted():self.stores["pc"].withdraw(uid(),"turn",self.op,mode="normal")
        pc.reconcile(srv.server_port,cfg)
        with self.assertRaisesRegex(ValueError,"withdrawal_pending"):cl.require_ready()
        self.assertIsNone(cl.require_recovery_lane())
        cl.close();self.gates["pc"].close()
        # Maintenance replication changes only the test stores and must not unlock cold boot.
        src,dst=self.stores["pc"],self.stores["cloud"]
        dst.ingest(src.export(dst.stats(mode="normal")["received"],mode="normal"),authenticated_peer="pc",mode="normal")
        cl=self.boot("cloud");pc=self.boot("pc")
        with self.assertRaisesRegex(ValueError,"cold_peer"):cl.require_ready()
        pc.reconcile(self.serve("cloud").server_port,cfg)
        self.assertIsNone(cl.require_ready());self.assertFalse(pc.status()["external_channels_authorized"])
    def test_wrong_purpose_pin_fence_and_noncreation(self):
        p=self.files["pc"]
        with self.assertRaises(ValueError):f.FormalPeerLedger.open(p["peer"],p["peerfloor"],profile=self.profile,node="pc")
        self.assertFalse(p["peer"].exists())
        with self.assertRaises(ValueError):
            bad_anchor=a.TrustAnchor("synthetic-only",self.anchor.authority,self.anchor.public_key,self.anchor.pinned_sha256)
            f.FormalDualProfile(bad_anchor,self.en,self.grant,self.crypto).validate()
        with self.assertRaisesRegex(ValueError,"pin_mismatch"):ids.installed_anchor(self.base/"root"/"public.json","0"*64)
        g=deepcopy(self.grant);g["payload"]["config_sha256"]["cloud"]=digest("modified")
        with self.assertRaises(ValueError):f.FormalDualProfile(self.anchor,self.en,g,self.crypto).validate()
        bad=deepcopy(self.g);bad["channels"]=["qq"]
        with self.assertRaises(ValueError):self.sign("boot-grant",bad)
        with self.assertRaisesRegex(ValueError,"confirmation_required"):self.sign("boot-grant",self.g,confirm="f"*64)
        self.bad["pc"]=True
        with self.assertRaisesRegex(ValueError,"fence_lost"):self.boot("pc")
        self.assertFalse(p["peer"].exists())
    def test_actual_cli_inspect_sign_expired_and_non_overwriting(self):
        draft=self.t/"proposal";out=self.t/"signed";env=self.t/"enrollment";put(draft,self.g);put(env,self.en)
        expected=ids.preview("boot-grant",self.g)["confirm_sha256"]
        buf=StringIO()
        with redirect_stdout(buf):self.assertEqual(ids.main(["inspect","--kind","boot-grant","--proposal",str(draft)]),0)
        self.assertEqual(json.loads(buf.getvalue())["confirm_sha256"],expected)
        args=["sign","--kind","boot-grant","--proposal",str(draft),"--openssl",str(self.crypto.path),"--openssl-sha256",self.crypto.sha,
              "--key-directory",str(self.base/"owner"),"--root-public",str(self.base/"root"/"public.json"),"--root-pin",self.anchor.pinned_sha256,
              "--confirm-sha256",expected,"--out-new",str(out),"--signed-enrollment",str(env)]
        with mock.patch.object(ids,"_ask",return_value=self.secret),redirect_stdout(StringIO()):
            self.assertEqual(ids.main(args),0);saved=out.read_bytes();self.assertEqual(ids.main(args),1);self.assertEqual(saved,out.read_bytes())
        self.assertNotIn(self.secret.encode(),saved)
        with self.assertRaisesRegex(ValueError,"expired"):self.profile.validate(self.g["until_ms"]+1)
        self.assertTrue((self.base/"owner"/"private.pk8").read_bytes().startswith(b"-----BEGIN ENCRYPTED PRIVATE KEY-----"))
    def test_distinct_contacts_and_native_provision_drift(self):
        altered=deepcopy(self.e);altered["lanes"]["pc"]["server_pin"]=altered["lanes"]["cloud"]["server_pin"]
        with self.assertRaises(ValueError):self.sign("enrollment",altered)
        self.stores["cloud"].append_turn(uid(),"合成漂移","違う。",context=self.stores["cloud"].freeze([],mode="normal"),mode="normal")
        with self.assertRaisesRegex(ValueError,"initial_drift"):self.boot("cloud")
        self.assertFalse(self.files["cloud"]["peer"].exists())

    def test_complete_cli_proposal_and_distinct_exact_pair_review(self):
        root=self.base/"root"/"public.json";ecfg=self.t/"enroll-new";gcfg=self.t/"grant-new";signed=self.t/"root-signed"
        for n in a.NODES:
            put(self.t/(n+".json"),{"node":n,"pair":self.pair,"epoch":self.epoch,"initial":self.local[n],"server_lane":self.lane_doc[n],
                "config_sha256":self.g["config_sha256"][n],"evidence_sha256":self.g["evidence_sha256"][n]})
        args=["--root-public",str(root),"--root-pin",self.anchor.pinned_sha256,"--pc-metadata",str(self.t/"pc.json"),
              "--cloud-metadata",str(self.t/"cloud.json")]
        window=["--from-ms",str(self.e["from_ms"]),"--until-ms",str(self.e["until_ms"])]
        openssl=["--openssl",str(self.crypto.path),"--openssl-sha256",self.crypto.sha]
        with redirect_stdout(StringIO()),mock.patch.object(ids,"_ask",return_value=self.secret):
            self.assertEqual(ids.main(["prepare","--kind","enrollment",*args,*window,"--out-new",str(ecfg),"--pc-public",str(self.base/"pc"/"public.json"),
                "--owner-public",str(self.base/"owner"/"public.json"),"--cloud-public",str(self.base/"cloud"/"public.json")]),0)
            self.assertEqual(ids._read(ecfg),self.e)
            self.assertEqual(ids.main(["sign","--kind","enrollment","--proposal",str(ecfg),"--root-public",str(root),"--root-pin",self.anchor.pinned_sha256,
                *openssl,"--key-directory",str(self.base/"root"),"--confirm-sha256",ids.preview("enrollment",self.e)["confirm_sha256"],"--out-new",str(signed)]),0)
            self.assertEqual(ids._read(signed),self.en)
            self.assertEqual(ids.main(["prepare","--kind","boot-grant",*args,*window,*openssl,"--signed-enrollment",str(signed),"--out-new",str(gcfg)]),0)
        grant=ids._read(gcfg);self.assertEqual(grant["evidence_sha256"],self.g["evidence_sha256"]);self.assertEqual(grant["channels"],[])
        other=ids._read(self.t/"pc.json");other["pair"]=uid();put(self.t/"other.json",other)
        args[args.index(str(self.t/"pc.json"))]=str(self.t/"other.json")
        nope=self.t/"refused"
        with redirect_stdout(StringIO()):
            self.assertEqual(ids.main(["prepare","--kind","boot-grant",*args,*window,*openssl,"--signed-enrollment",str(signed),"--out-new",str(nope)]),1)
        self.assertFalse(nope.exists())
