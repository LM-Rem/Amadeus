"""Independent pc/cloud child processes, actual pinned loopback mutual witness."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from uuid import uuid4
from threading import Thread
from queue import Queue,Empty
from hashlib import sha256
from shutil import copyfile
import base64,json,os,subprocess,sys,time
from amadeus import web_component_dual_witness as d,web_component_formal_activation as a
from amadeus.web_component_online_witness import MARKER
from amadeus.web_memory_component_store import ComponentStore
from amadeus.web_component_external_witness import ComponentExternalWitness
from amadeus.p9_pilot import certificate_id
from research.clients.web_tls_fixture import _openssl_bin,make_test_pair

def uid():return str(uuid4())
def h(p):return sha256(p.read_bytes()).hexdigest()
def cp(a,b):
    copyfile(a,b)
    if os.name=="posix":b.chmod(0o600)
def put(p,o):
    p.write_text(json.dumps(o,ensure_ascii=False),encoding="utf8")
    if os.name=="posix":p.chmod(0o600)
class Child:
    def __init__(self,root,node):
        self.p=subprocess.Popen([sys.executable,"-B","-X","utf8","-m","research.clients.web_component_dual_witness273",str(root),node],
          stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,encoding="utf8",
          creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
        self.q=Queue()
        def read():
            for line in self.p.stdout:self.q.put(line)
        self.t=Thread(target=read,daemon=True);self.t.start();self.first=self.get();self.port=self.first.get("port")
    def get(self):
        try:return json.loads(self.q.get(timeout=35))
        except Empty:raise RuntimeError("fixture child timeout") from None
    def call(self,action,**kw):
        self.p.stdin.write(json.dumps({"action":action,**kw})+"\n");self.p.stdin.flush();return self.get()
    def close(self):
        if self.p.poll() is None:
            try:self.call("close");self.p.wait(5)
            except Exception:self.p.kill();self.p.wait(5)
        for f in (self.p.stdin,self.p.stdout,self.p.stderr):
            if f and not f.closed:f.close()
class Dual273(TestCase):
    @classmethod
    def setUpClass(cls):
        r=cls.keyroot=Path(cls.enterClassContext(TemporaryDirectory(prefix="dual273-keys-"))).resolve();cls.exe=Path(_openssl_bin()).resolve()
        cls.crypto=a.OpenSSLVerifier(cls.exe,h(cls.exe));cls.keys={};cls.pub={}
        for role in ("owner","root","pc","cloud"):
            key=r/(role+".key");pub=r/(role+".der")
            cls.openssl("genpkey","-algorithm","ED25519","-out",str(key));cls.openssl("pkey","-in",str(key),"-pubout","-outform","DER","-out",str(pub))
            cls.keys[role]=key;cls.pub[role]=base64.b64encode(pub.read_bytes()).decode("ascii")
        cls.lanes={}
        for n in a.NODES:
            t=r/n;t.mkdir();cls.lanes[n]=make_test_pair(t,openssl=str(cls.exe))
    @classmethod
    def openssl(cls,*args):
        subprocess.run([str(cls.exe),*args],cwd=cls.keyroot,timeout=15,check=True,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.PIPE)
    @classmethod
    def sign(cls,role,kind,p):
        with TemporaryDirectory(dir=cls.keyroot) as d_:
            pth=Path(d_);msg=pth/"m";sig=pth/"s";msg.write_bytes(d.msg(kind,p))
            cls.openssl("pkeyutl","-sign","-inkey",str(cls.keys[role]),"-rawin","-in",str(msg),"-out",str(sig))
            return {"payload":p,"signature":sig.read_bytes().hex()}
    def setUp(self):
        self.root=Path(self.enterContext(TemporaryDirectory(prefix="dual273-pair-"))).resolve()
        (self.root/MARKER).write_bytes(b"isolated synthetic witness only\n");self.pair=uid();self.epoch=uid();self.nodes={};self.stores={}
        k=self.root/"keys";k.mkdir(mode=0o700)
        for n in a.NODES:
            cp(self.keys[n],k/(n+".key"))
            dirs={x:self.root/(n+"-"+x) for x in ("data","nativefloor","localw","peer","peerfloor")}
            for p in dirs.values():p.mkdir(mode=0o700)
            data=dirs["data"]/"native.db";floor=dirs["nativefloor"]/"floor.db"
            self.stores[n]=ComponentStore.initialize(data,floor,pair=self.pair,node=n)
            self.nodes[n]={"data":str(data),"floor":str(floor),"witness":str(dirs["localw"]/"w.db"),
                           "peer":str(dirs["peer"]/"peer.db"),"peer_floor":str(dirs["peerfloor"]/"floor.db"),"sign_key":str(k/(n+".key"))}
        self.initial_op=uid()
        s=self.stores["cloud"];s.append_turn(self.initial_op,"合成初始普通原话","合成回答",context=s.freeze([],mode="normal"),mode="normal")
        self.stores["pc"].ingest(s.export(0,mode="normal"),authenticated_peer="cloud",mode="normal")
        marks={}
        for n in a.NODES:
            w=ComponentExternalWitness.initialize(Path(self.nodes[n]["witness"]),tuple(self.stores.values()))
            marks[n]=d.native_snapshot(self.stores[n],w,self.epoch)
        lanes={};server_cfg={};client_cfg={}
        for server_node,pair in self.lanes.items():
            folder=self.root/("certs-"+server_node);folder.mkdir(mode=0o700)
            cache={}
            for config in pair:
                for key in ("ca","cert","key"):
                    p=config[key]
                    if p not in cache:cache[p]=folder/p.name;cp(p,cache[p])
            server,client=[{k:str(cache[v]) if k in ("ca","cert","key") else v for k,v in config.items()} for config in pair]
            other="pc" if server_node=="cloud" else "cloud";server_cfg[server_node]=server;client_cfg[other]=client
            lanes[server_node]={"server_pin":certificate_id(Path(server["cert"])),"client_pin":certificate_id(Path(client["cert"])),"ca_pin":certificate_id(Path(server["ca"]))}
        now=int(time.time()*1000);self.anchor=a.TrustAnchor("synthetic-only",uid(),self.pub["root"],a._pin(self.pub["root"]))
        e={"format":d.FORMAT,"purpose":"synthetic-only","root":self.anchor.authority,"pair":self.pair,"epoch":self.epoch,
           "roles":{n:{"authority":uid(),"domain":uid(),"key":self.pub[n]} for n in ("owner","cloud","pc")},
           "lanes":lanes,"initial":marks,"from_ms":now-10000,"until_ms":now+300000}
        en=self.sign("root","enrollment",e)
        risk={"format":d.FORMAT,"purpose":"synthetic-only","enrollment":a.digest(en),"pair":self.pair,"epoch":self.epoch,"approval":uid(),
              "scope":"dual-domain-profile-only","risk_text":d.RISK_STATEMENT,"production_permission":False,"no_new_cost":True}
        sig=self.sign("owner","risk",risk);self.profile=d.DualProfile(self.anchor,en,sig,self.crypto,now)
        for n in a.NODES:
            self.nodes[n].update(server_tls=server_cfg[n],client_tls=client_cfg[n])
            d.DualLedger.initialize_fixture(Path(self.nodes[n]["peer"]),Path(self.nodes[n]["peer_floor"]),profile=self.profile,node=n,synthetic_root=self.root)
            self.stores[n].close()
        cfg={"anchor":{"purpose":self.anchor.purpose,"authority":self.anchor.authority,"public_key":self.anchor.public_key,"pinned_sha256":self.anchor.pinned_sha256},
             "enrollment":en,"risk":sig,"openssl":str(self.exe),"openssl_sha":h(self.exe),"nodes":self.nodes}
        put(self.root/"fixture.json",cfg)
        self.backup=self.root/"old-pc";self.backup.mkdir(mode=0o700)
        for k in ("data","floor","witness","peer","peer_floor"):cp(Path(self.nodes["pc"][k]),self.backup/k)
        self.children={};self.addCleanup(lambda:[p.close() for p in self.children.values()])
    def start(self,node):
        c=Child(self.root,node);self.children[node]=c;return c
    def stop(self,node):
        if node in self.children:self.children.pop(node).close()
    def both(self):
        c=self.start("cloud");p=self.start("pc");self.assertIsNotNone(c.port,c.first);self.assertIsNotNone(p.port,p.first);return c,p
    def sync(self):
        # Owned maintenance fixture harness only; witness control itself uses
        # actual pinned mTLS. Each child applies its own native ledger receipt.
        for src,dst in (("cloud","pc"),("pc","cloud")):
            a_,b=self.children[src],self.children[dst]
            after=b.call("status")["native"]["received"]
            while batch:=a_.call("export",after=after)["batch"]:
                self.assertNotIn("error",b.call("ingest",batch=batch));after=batch[-1]["seq"]
    def test_real_children_mtls_cold_gate_offline_running_and_restart_requires_peer(self):
        c,p=self.both();self.assertEqual(p.call("append")["error"],"dual_cold_boot_recovery_gate")
        self.assertTrue(p.call("reconcile",port=c.port)["running_fixture"])
        self.assertTrue(c.call("status")["runtime"]["running_fixture"]);self.assertFalse(c.call("status")["runtime"]["production_allowed"])
        self.assertEqual(p.call("replay")["error"],"dual_challenge_replay_or_changed")
        self.stop("cloud");self.assertNotIn("error",p.call("append"));self.assertIn("error",p.call("reconcile",port=c.port))
        self.assertTrue(p.call("status")["runtime"]["running_fixture"]);self.stop("pc")
        p=self.start("pc");self.assertEqual(p.call("append")["error"],"dual_cold_boot_recovery_gate")
        self.assertIn("error",p.call("reconcile",port=c.port));c=self.start("cloud")
        self.assertEqual(p.call("reconcile",port=c.port)["error"],"dual_recovery_sync_required")
        self.sync();self.assertTrue(p.call("reconcile",port=c.port)["running_fixture"])
    def test_whole_pc_rollback_after_peer_witnessed_rejected(self):
        c,p=self.both();self.assertTrue(p.call("reconcile",port=c.port)["running_fixture"]);self.assertNotIn("error",p.call("append"))
        self.assertTrue(p.call("reconcile",port=c.port)["running_fixture"])
        self.assertGreater(c.call("status")["retained"]["head"],0)
        self.stop("pc")
        for k in ("data","floor","witness","peer","peer_floor"):cp(self.backup/k,Path(self.nodes["pc"][k]))
        p=self.start("pc");self.assertIsNotNone(p.port,p.first)
        self.assertEqual(p.call("reconcile",port=c.port)["error"],"dual_peer_rollback")
        self.assertEqual(p.call("append")["error"],"dual_cold_boot_recovery_gate")
    def test_remote_known_withdrawal_blocks_source_until_real_native_ingest(self):
        c,p=self.both();self.assertTrue(p.call("reconcile",port=c.port)["running_fixture"])
        self.assertTrue(p.call("withdraw",op=self.initial_op)["withdrawn"])
        self.assertTrue(p.call("reconcile",port=c.port)["running_fixture"])
        self.assertEqual(c.call("gate")["error"],"dual_known_peer_withdrawal_pending")
        self.assertEqual(c.call("append")["error"],"dual_known_peer_withdrawal_pending")
        self.sync();self.assertTrue(c.call("gate")["fixture_source_allowed"])
    def test_local_business_and_floor_rollback_retained_local_witness_refuses_even_offline(self):
        c,p=self.both();self.assertTrue(p.call("reconcile",port=c.port)["running_fixture"]);self.assertNotIn("error",p.call("append"))
        self.stop("pc");self.stop("cloud")
        for k in ("data","floor"):cp(self.backup/k,Path(self.nodes["pc"][k]))
        p=self.start("pc");self.assertEqual(p.first.get("error"),"external_witness_rollback")
    def test_wrong_risk_text_or_real_startup_never_promoted(self):
        r=dict(self.profile.risk["payload"]);r["risk_text"]="ignored limitations"
        x=d.DualProfile(self.anchor,self.profile.enrollment,self.sign("owner","risk",r),self.crypto,self.profile.now_ms)
        with self.assertRaisesRegex(ValueError,"dual_owner_risk_not_exact"):x.validate()
        with self.assertRaisesRegex(ValueError,"dual_real_owner_and_startup_authorization_unavailable"):d.require_real_dual_startup()
