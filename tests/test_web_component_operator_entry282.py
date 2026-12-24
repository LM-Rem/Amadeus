"""Actual signed two-peer gate + HTTPS UI, actual native sync and frozen-slot bytes.
Only locally generated identities, fixed replies, temporary SQLite and loopback."""
from contextlib import ExitStack,closing
from hashlib import sha256
from http.client import HTTPSConnection
import json,os,shutil,sqlite3,subprocess,sys,tempfile,unittest,zipfile
from pathlib import Path
from types import SimpleNamespace as NS
from uuid import uuid4
from amadeus.web_amf2_runtime import LoopbackModel
from amadeus.web_component_operator_entry import internal_browser
from amadeus.web_component_operator_services import maintenance,advance,signed_listener
from amadeus.web_component_operator_binding import HeldLegacy
from amadeus.web_component_synced_host import SyncSpec
from amadeus.web_component_transport import PeerReceipt
from amadeus.web_component_persistent_host import _ServiceLease
from amadeus.web_memory_component_index import ComponentMemoryIndex
from amadeus.p9_pilot import certificate_id
from research.clients.web_tls_fixture import make_test_pair
from research.clients.web_amf2_runtime213 import Browser
from tests import test_web_component_formal_dual280 as support
from tools import component_control_boot282 as boot
UID=lambda:str(uuid4())
class Local(LoopbackModel):
    def __init__(self):self.model="local-fixture:1";self.count=0
    def weights(self):return "c"*64
    def generate(self,ctx,prompt,cancel,*,history_ticket):
        if self.weights()!=history_ticket:raise ValueError("fixture_ticket")
        self.count+=1;return "ええ、わかった。｜嗯，明白了。"
class Operator282(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        support.FormalDual280.setUpClass();cls.addClassCleanup(support.FormalDual280.doClassCleanups)
    def listener(self,h,n):
        from threading import Thread
        srv=signed_listener(h.gates[n],h.lanes[n][0],0)
        t=Thread(target=srv.serve_forever,kwargs={"poll_interval":.02},daemon=True);t.start()
        self.addCleanup(srv.server_close);self.addCleanup(t.join,3);self.addCleanup(srv.shutdown);return srv
    def fixtures(self):
        h=support.FormalDual280();h.setUp();self.addCleanup(h.doCleanups);return h
    def test_internal_browser_real_gate_chat_agenda_and_withdrawal(self):
        h=self.fixtures();p=h.boot("pc");h.boot("cloud")
        srv=self.listener(h,"cloud");p.reconcile(srv.server_port,h.lanes["cloud"][1])
        d=h.t/"browser";d.mkdir(mode=0o700);sc,_=make_test_pair(d)
        cfg=NS(port=0,cert=sc["cert"],key=sc["key"]);pw="private-synthetic-browser-pass"
        idx=ComponentMemoryIndex.initialize(h.t/"ind.db",h.stores["pc"]);self.addCleanup(idx.close)
        m=Local()
        with internal_browser(cfg,pw,h.stores["pc"],idx,h.witness["pc"],p,m,allow_text=True) as server:
            b=Browser(server,sc["ca"])
            self.assertEqual(b.post("login",{"password":pw,"device_name":"test"})[0],200)
            def get(path):
                with closing(HTTPSConnection("127.0.0.1",server.server_port,context=b.ssl,timeout=5)) as con:
                    con.request("GET",path,headers=b.headers);r=con.getresponse();return r.status,r.read()
            self.assertEqual(get("/")[0],200)
            key=UID();status,data=b.post("agenda",{"op_id":key,"title":"synthetic-N","date":"2026-12-27"})
            self.assertEqual((status,data.get("id")),(200,key),data);self.assertIn(b"synthetic-N",get("/api/state")[1])
            status,data=b.post("current76/new",{"op_id":UID(),"text":"测试问候","confirm_current_text":True})
            self.assertEqual(status,200,data);self.assertEqual(m.count,1)
            status,reply=b.post("current76/show",{"turn":data["turn"]})
            self.assertEqual(status,200,reply);self.assertIn("明白",str(reply))
            self.assertEqual(b.post("delete",{"op_id":UID(),"id":key})[0],200)
            self.assertNotIn(b"synthetic-N",get("/api/state")[1])
            self.assertNotEqual(b.post("current76/speak",{})[0],200)
            h.bad["pc"]=True
            status,body=get("/api/state");self.assertEqual(status,503);self.assertEqual(json.loads(body),{"error":"operator_unavailable"})
    def test_incremental_native_recovery_and_continuous_ordinary_exchange(self):
        h=self.fixtures();p=h.boot("pc");c=h.boot("cloud");srv=self.listener(h,"cloud")
        import socket
        with socket.socket() as so:so.bind(("127.0.0.1",0));port=so.getsockname()[1]
        with ExitStack() as st:
            sd=h.t/"sync-tls";sd.mkdir(mode=0o700);sc,cc=make_test_pair(sd)
            native={}
            for node,other,g,local,peer in (("cloud","pc",c,sc,cc),("pc","cloud",p,cc,sc)):
                d=h.t/(node+"-receipt");d.mkdir(mode=0o700);rp=d/"receipt.db";store=h.stores[node]
                PeerReceipt.initialize(rp,store);lease=st.enter_context(_ServiceLease(store.path.parent))
                cfg=NS(node=node,pair=h.pair,state=store.path.parent,floor=store.floor,witness=h.witness[node].path,cert=h.lanes[node][0]["cert"])
                spec=SyncSpec(h.pair,node,other,rp,local["ca"],local["cert"],local["key"],certificate_id(local["cert"]),certificate_id(peer["cert"]),port)
                native[node]=st.enter_context(maintenance(spec,cfg,g,lease))
            with self.assertRaises(ValueError):native["pc"].exchange()
            step=lambda:advance(p,srv.server_port,h.lanes["cloud"][1],native["pc"])
            self.assertTrue(step())
            key=UID();h.stores["pc"].append_agenda(key,UID(),'{"date":"2026-12-27","title":"S"}',mode="normal")
            self.assertTrue(step());self.assertEqual(h.stores["cloud"].stats(mode="normal")["received"],h.stores["pc"].stats(mode="normal")["head"])
            # Cold PC after disjoint ordinary cloud write cannot serve. Signed
            # maintenance transfers actual new event before fresh ordinary admission.
            p.close();p=h.boot("pc");native["pc"].link.gate=p
            h.stores["cloud"].append_agenda(key,UID(),'{"date":"2026-12-28","title":"S"}',mode="normal")
            with self.assertRaises(ValueError):p.require_ready()
            for _ in range(4):
                if step():break
            self.assertIsNone(p.require_ready());self.assertEqual(h.stores["pc"].stats(mode="normal")["received"],h.stores["cloud"].stats(mode="normal")["head"])
    def test_held_old_owner_and_no_repeated_full_hash(self):
        with tempfile.TemporaryDirectory() as t:
            root=Path(t).resolve();legacy={};ret={};hashes={}
            for k in ("business","sync","owner"):
                p=root/(k+".db")
                with closing(sqlite3.connect(p)) as db:db.execute("CREATE TABLE ghost(i)");db.commit()
                os.chmod(p,0o600);ret[k]=p
                if k!="owner":
                    q=root/("cold-"+k+".db");shutil.copy2(p,q);legacy[k]=str(p);legacy["cold_"+k]=str(q);hashes["pc/"+k]=sha256(q.read_bytes()).hexdigest()
            with HeldLegacy({"node":"pc","legacy":legacy},hashes,ret) as held:
                for p in ret.values():
                    with closing(sqlite3.connect(p,timeout=0)) as db:
                        with self.assertRaises(sqlite3.OperationalError):db.execute("BEGIN IMMEDIATE")
                held.check();held.check()
            with closing(sqlite3.connect(ret["owner"],timeout=0)) as db:db.execute("BEGIN IMMEDIATE")
    def test_standalone_exact_slot(self):
        root=Path(__file__).resolve().parents[1];p=root/"tools"/"component_control_boot282.py"
        with tempfile.TemporaryDirectory() as t:
            dst=Path(t).resolve();slot=dst/"slot";slot.mkdir();(slot/"amadeus").mkdir()
            name="amadeus/__init__.py";data=b"# synthetic\n";(slot/name).write_bytes(data)
            rows=[{"bytes":len(data),"path":name,"sha256":boot.h(data)}]
            man=boot.canonical({"content_sha256":boot.h(boot.canonical(rows)),"files":rows,"format":"amadeus-product-282-v1","mode":"offline-source-slot-not-deployed"})
            (slot/"MANIFEST282.json").write_bytes(man);z=dst/"source.zip"
            with zipfile.ZipFile(z,"w") as f:f.writestr("MANIFEST282.json",man);f.writestr(name,data)
            cmd=[sys.executable,"-I","-S","-B",str(p),"attest-slot","--slot",str(slot),"--archive",str(z),"--release-sha256",boot.h(z.read_bytes())]
            q=subprocess.run(cmd,capture_output=True,check=False);self.assertEqual(q.returncode,0,q.stdout);self.assertIs(json.loads(q.stdout)["startup_granted"],False)
            (slot/"extra.py").write_bytes(b"# not reviewed");q=subprocess.run(cmd,capture_output=True,check=False);self.assertNotEqual(q.returncode,0)

