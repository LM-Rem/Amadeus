"""#287: Independent synthetic integration of sealed AMF1 sources and formal components.

The runner never accepts a real configuration, secret, path, service, model, or
OS trust-root override. Its two children import the reviewed temporary source
slot; they exercise the inner formal components, not pretend an actual OS
trusted installation exists. Historical source attestation uses the independent
reviewed #284 release; the complete journey uses the reviewed #301 release in
an isolated subprocess, including its preparation and signed runtime code.
No current checkout source is repinned under an old build allowlist. No
external requests.
"""
from contextlib import ExitStack, closing
from hashlib import sha256
import json
from http.client import HTTPSConnection
import ssl
import os
from pathlib import Path
from queue import Queue, Empty
import shutil
import socket
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Thread
import time
from types import SimpleNamespace
import unittest
from uuid import uuid4


FROZEN284="27445d142476197250d1a1282f33f85706410908861f12f74a0dd63a24e90ccf"
FROZEN301="975a7e01d94ea4c3190f48813ca8819a8b5a2e7f4a81c8a902ee36af17a7cded"


def uid():return str(uuid4())
def sha(p):return sha256(p.read_bytes()).hexdigest()
def folder(p):p.mkdir(mode=0o700);return p
def protected(p):
    if os.name=="posix":p.chmod(0o600)
    return p

def put(p,obj):
    p.write_text(json.dumps(obj,ensure_ascii=True,sort_keys=True,separators=(",",":")),encoding="ascii")
    return protected(p)


def port():
    with socket.socket() as s:s.bind(("127.0.0.1",0));return s.getsockname()[1]


class Child:
    def __init__(self,argv,cwd):
        self.q=Queue();self.errors=[]
        env=dict(os.environ);env.pop("PYTHONPATH",None);env.pop("PYTHONSTARTUP",None)
        self.p=subprocess.Popen(argv,cwd=cwd,env=env,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,
            text=True,encoding="utf8",creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
        def read():
            for row in self.p.stdout:self.q.put(row)
            self.q.put(None)
        def err():
            for row in self.p.stderr:self.errors.append(row)
        Thread(target=read,daemon=True).start();Thread(target=err,daemon=True).start()
    def read(self,timeout=45):
        try:row=self.q.get(timeout=timeout)
        except Empty:raise AssertionError("fixture child timeout: "+"".join(self.errors)[-2000:]) from None
        if row is None:raise AssertionError("fixture child failed: "+"".join(self.errors)[-2000:])
        return json.loads(row)
    def send(self,line):self.p.stdin.write(line+"\n");self.p.stdin.flush();return self.read()
    def wait(self):return self.p.wait(timeout=15)
    def close(self):
        if self.p.poll() is None:
            try:self.p.stdin.write("STOP\n");self.p.stdin.flush();self.p.wait(timeout=8)
            except (OSError,subprocess.TimeoutExpired):self.p.terminate();self.p.wait(timeout=6)
        for f in (self.p.stdin,self.p.stdout,self.p.stderr):
            if not f.closed:f.close()


class Browser:
    """Test-only HTTPS transport, independent of unshipped research modules."""
    def __init__(self,server,ca):
        self.server=server;self.ssl=ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        self.ssl.load_verify_locations(cafile=ca)
        self.headers={"Origin":server.origin,"Content-Type":"application/json"}
    def post(self,path,data):
        with closing(HTTPSConnection("127.0.0.1",self.server.server_port,context=self.ssl,timeout=10)) as conn:
            conn.request("POST","/api/"+path,json.dumps(data).encode(),self.headers)
            response=conn.getresponse();result=json.loads(response.read())
            if path=="login" and response.status==200:
                self.headers.update({"Cookie":response.getheader("Set-Cookie").split(";")[0],"X-CSRF-Token":result["csrf"]})
            return response.status,result


class Joint287(unittest.TestCase):
    def setUp(self):
        self.root=Path(self.enterContext(TemporaryDirectory(prefix="amadeus-283-287-"))).resolve()
        self.epoch,self.approval,self.freeze=uid(),uid(),uid()
    def open_frozen(self,number):
        if number==284:
            from tools import build_live_update284 as build
            self.release=FROZEN284
        elif number==301:
            from tools import build_live_update301 as build
            self.release=FROZEN301
        else:raise AssertionError("unknown reviewed fixture")
        # The expected hash is the externally reviewed immutable release, not
        # a hash calculated from the changing working tree or supplied sidecar.
        repo=Path(__file__).resolve().parents[1]
        self.archive=repo/"build"/("product"+str(number))/self.release[:16]/build.BUNDLE
        if not self.archive.is_file():self.skipTest("reviewed historical source fixture missing: "+str(self.archive.relative_to(repo)))
        self.slot=self.root/"slot";self.att=build.verify(self.archive,self.release,extract=self.slot)
        self.bootstrap=self.slot/"tools"/"component_control_boot282.py"
    def bootstrap_attest(self):
        return subprocess.run([sys.executable,"-I","-S","-B",str(self.bootstrap),"attest-slot","--slot",str(self.slot),
            "--archive",str(self.archive),"--release-sha256",self.release],capture_output=True,text=True,encoding="utf8",timeout=30)
    def test_real_slot_bootstrap_attestation_refuses_extra_source(self):
        self.open_frozen(284)
        r=self.bootstrap_attest();self.assertEqual(r.returncode,0,r.stdout+r.stderr)
        receipt=json.loads(r.stdout);self.assertEqual(receipt["release_sha256"],self.release)
        self.assertTrue(receipt["source_only"]);self.assertFalse(receipt["startup_granted"])
        self.assertEqual(receipt["files"],self.att["payload_files"])
        extra=self.slot/"amadeus"/"fixture287_unlisted.py";extra.write_text("# synthetic extra\n",encoding="ascii")
        r=self.bootstrap_attest();self.assertNotEqual(r.returncode,0);self.assertFalse(json.loads(r.stdout)["started"])
    def run_frozen_journey(self,case):
        self.open_frozen(301)
        r=self.bootstrap_attest();self.assertEqual(r.returncode,0,r.stdout+r.stderr)
        self.assertEqual(json.loads(r.stdout)["release_sha256"],FROZEN301)
        # Preparation/selection/retirement and both runtime children all read
        # code from ONE extracted reviewed slot, even after the worktree changes.
        job=subprocess.run([sys.executable,"-I","-S","-B",str(Path(__file__).resolve()),"fixture-suite",str(self.root),case],
                           cwd=self.slot,capture_output=True,text=True,encoding="utf8",timeout=240)
        self.assertEqual(job.returncode,0,job.stdout+job.stderr[-6000:]);self.assertEqual(json.loads(job.stdout),{"verified":case,"release":FROZEN301})
    @unittest.skipUnless(os.name=="posix","complete cloud retirement mask test uses POSIX; formal PC runtime is not simulated")
    def test_real_cold_capture_selection_retirement_and_held_binding(self):
        self.run_frozen_journey("retirement")
    @unittest.skipUnless(os.name=="posix","real cloud retirement fixture masks require POSIX")
    def test_sealed_replay_signed_two_process_ui_and_crash_recovery(self):
        self.run_frozen_journey("lifecycle")
    def cold_pair(self):
        from amadeus import web_component_cold_capture as cap
        from amadeus import web_live_replication as oldpc
        from amadeus.qq_channel import QQInbox
        from amadeus.qq_core import QQConversation
        from amadeus.qq_cloud_budget import DailyQQCloudBudget
        from amadeus.qq_proactive import QQProactiveOutbox,Policy
        from research.clients.web_amf2_migration145 import create_fixture
        f=create_fixture(self.root/"old-fixture");self.addCleanup(f.stop)
        self.src={r:f.root/"legacy"/r for r in cap.OTHER};self.qq=folder(self.root/"old-qq")
        self.owner="synthetic-owner-287"
        QQInbox.initialize(self.qq/cap.QQ["inbox"],self.owner)
        QQConversation.initialize(self.qq/cap.QQ["dialogue"],owner_id=self.owner)
        QQProactiveOutbox(self.qq/cap.QQ["proactive"],self.owner,policy=Policy(daily_cap=16,quiet_start=None,quiet_end=None,cooldown_seconds=0))
        budget=self.qq/cap.QQ["daily_cloud"]
        DailyQQCloudBudget.initialize(budget,self.owner,"qwen-flash","llm-fixture287",16)
        DailyQQCloudBudget(budget,self.owner).debit("fixture:old-spent","qwen-flash","llm-fixture287.cn-beijing.maas.aliyuncs.com","/compatible-mode/v1/chat/completions")
        self.agenda,self.dead=uid(),uid()
        f.pc.state("chat",{"op_id":uid(),"text":"SYNTHETIC 287 PC 原话"})
        f.cloud.state("chat",{"op_id":uid(),"text":"SYNTHETIC 287 ECS 原话"})
        f.pc.state("agenda",{"op_id":self.agenda,"title":"合成灰色文件夹","date":"2032-05-12"})
        f.cloud.state("agenda",{"op_id":self.dead,"title":"不复活的合成记录","date":"2032-01-01"})
        f.settle();f.pc.state("delete",{"id":self.dead,"op_id":uid()});f.settle()
        pcid=f.expected["pc"];f.stop()
        p=self.src["pc"]/"owner.sqlite3"
        with closing(sqlite3.connect(p)) as db,db:
            db.execute("PRAGMA application_id="+str(oldpc._OWNER_APP))
            db.execute("CREATE TABLE owner (singleton INTEGER PRIMARY KEY CHECK(singleton=1),identity TEXT NOT NULL)")
            db.execute("INSERT INTO owner VALUES(1,?)",(pcid,))
        protected(p)
        for n in cap.OTHER:
            for p in cap._paths(self.src[n],n,self.qq if n=="cloud" else None).values():protected(p)
        self.cold={n:self.root/(n+"-cold") for n in cap.OTHER};ex={n:folder(self.root/(n+"-exchange")) for n in cap.OTHER}
        children={}
        for n in cap.OTHER:
            args=[sys.executable,"-B","-X","utf8","-m","amadeus.web_component_cold_capture","hold","--role",n,
                "--state",str(self.src[n]),"--cold",str(self.cold[n]),"--exchange",str(ex[n]),"--freeze-decision",self.freeze,
                "--cold-approval",self.approval,"--ack-existing-writers-stopped","--ack-private-paths-and-approved-copy"]
            if n=="cloud":args.extend(("--qq-state",str(self.qq)))
            c=children[n]=Child(args,self.slot);self.addCleanup(c.close)
            self.assertEqual(c.read().get("status"),"waiting_for_peer_ready_then_capture")
        for stage,cmd,want in (("ready","capture","waiting_for_peer_prepared_then_seal"),("prepared","seal","sealed_keep_all_old_services_stopped")):
            for n,peer in cap.OTHER.items():shutil.copy2(ex[n]/(n+"."+stage+".json"),ex[peer]/(n+"."+stage+".json"))
            for n,c in children.items():
                status=c.send(cmd);self.assertEqual(status.get("status"),want,(n,cmd,status))
        for c in children.values():self.assertEqual(c.wait(),0);c.close()
        pair=cap.verify_pair(self.cold["cloud"],self.cold["pc"],expected_approval=self.approval)
        self.cold_hashes=pair["files_sha256"]
    def selection(self):
        from amadeus import web_component_migration_runbook as book, web_component_offline_migration as old
        from amadeus import web_component_operator_entry as op
        c=book.classification(self.cold["cloud"],self.cold["pc"],self.approval);self.assertEqual(c["eligible_user_count"],2)
        self.sel=self.root/"selection.json";policy=dict(format=book.POLICY,approval=self.approval,decision=uid(),proof_digest=c["proof_digest"],strategy="all_eligible",included_user_ops=[],excluded_user_ops=[])
        r=book.make_selection(self.cold["cloud"],self.cold["pc"],policy,output=self.sel);self.assertEqual(r["selected_count"],2)
        self.inspection=self.root/"inspection";self.floor=self.root/"inspection-floor"
        r=old.convert(self.cold["cloud"],self.cold["pc"],old.Selection.read(self.sel),target=self.inspection,floor=self.floor)
        self.assertTrue(r["candidate_created"])
        self.conversion=self.inspection/"inspection-manifest.json"
        self.review=op.review_cold(self.cold["cloud"],self.cold["pc"],self.approval,self.sel,self.conversion)
        self.assertFalse(self.review["startup_allowed"]);self.assertEqual(self.review["file_hashes"],self.cold_hashes)
        self.pair=self.review["pair"]
    def retire(self):
        from amadeus import web_component_legacy_fence283 as fs
        self.manifests={};self.retired={}
        # This synthetic Linux test uses masks under its own temp root, not systemd.
        masks=folder(self.root/"masks")
        for u in fs.UNITS:(masks/u).symlink_to("/dev/null")
        for n in ("cloud","pc"):
            slots={"business":dict(old=str(self.src[n]),retired=str(self.src[n].with_name(n+"-retired")))}
            if n=="cloud":slots["qq"]=dict(old=str(self.qq),retired=str(self.root/"retired-qq"))
            layout=dict(format=fs.FMT,profile="synthetic",node=n,pair=self.pair,epoch=self.epoch,decision=self.freeze,
                        fixture_root=str(self.root),slots=slots,units=sorted(fs.UNITS) if n=="cloud" else [])
            before=fs.observe_before(layout)
            for slot,row in slots.items():
                old,new=map(Path,(row["old"],row["retired"]))
                self.assertIn(self.root,old.parents);self.assertIn(self.root,new.parents);self.assertFalse(new.exists())
                old.rename(new);old.write_bytes(fs.marker_bytes(n,self.pair,self.epoch,self.freeze,slot));protected(old)
            raw=fs._json(fs.observe_layout(layout,before=before));p=self.root/(n+"-retired.json");p.write_bytes(raw);protected(p)
            self.manifests[n]=p
            g=fs.LegacyPathFence.from_manifest(p,expected_sha256=sha(p),node=n,pair=self.pair,epoch=self.epoch,profile="synthetic")
            self.retired[n]=g.retired_files()
    def check_retirement(self):
        from amadeus.web_component_operator_binding import HeldLegacy
        from amadeus.web_component_persistent_host import NodeSpec,validate_existing
        from amadeus.web_live_replication import _pc_pair
        from amadeus import web_component_cold_capture as cap
        self.cold_pair();self.selection();self.retire()
        # Exact copy of eight captured files plus preserved original PC owner file.
        for n in ("pc","cloud"):
            originals=self.retired[n];paths=cap._paths(self.cold[n],n,self.cold[n]/"qq" if n=="cloud" else None)
            c={"node":n,"legacy":{k:str(originals[k]) for k in ("business","sync")}}
            c["legacy"].update({"cold_"+k:str(paths[n+"/"+k]) for k in ("business","sync")})
            if n=="cloud":c["qq"]={"files":{k:str(originals[k]) for k in cap.QQ},"cold":{k:str(paths["qq/"+k]) for k in cap.QQ}}
            with HeldLegacy(c,self.review["file_hashes"],originals) as hold:
                hold.check()
                for p in originals.values():
                    with closing(sqlite3.connect(p,timeout=0,isolation_level=None)) as db,self.assertRaises(sqlite3.OperationalError):db.execute("BEGIN IMMEDIATE")
            for k,p in originals.items():
                name=("qq/" if k in cap.QQ else n+"/")+k
                if name in self.cold_hashes:self.assertEqual(sha(p),self.cold_hashes[name])
        with self.assertRaises((ValueError,OSError)):
            with _pc_pair(self.src["pc"]):self.fail("retired old PC accepted")
        # Inspection stays inspection, even with an owner candidate marker inside.
        d=self.inspection/"pc"
        with self.assertRaisesRegex(ValueError,"inspection_only"):
            validate_existing(NodeSpec(d,self.floor/"pc"/"native.floor",self.root/"none",self.root/"none2",self.root/"none3",self.pair,"pc"))
        self.assertTrue((self.inspection/"INSPECTION_ONLY").is_file())

    def candidate_pair(self):
        from amadeus import web_component_candidate_provision as prep,web_component_formal_activation as a,web_component_formal_dual as d
        from amadeus.web_component_dual_witness import native_snapshot,RISK_STATEMENT
        from amadeus.web_component_operator_binding import digest,HeldLegacy
        from amadeus.web_component_legacy_fence283 import LegacyPathFence
        from amadeus.web_component_persistent_host import NodeSpec,WitnessBoundStore,validate_existing
        from amadeus.web_component_external_witness import ComponentExternalWitness
        from amadeus import web_component_cold_capture as cap
        from amadeus.p9_pilot import certificate_id
        from research.clients.web_tls_fixture import make_test_pair,_openssl_bin
        from tools import component_owner_identity280 as ids
        self.files={};self.browser={};self.ports={};self.lanes={};self.configs={};self.cfg_file={}
        self.crypto=a.OpenSSLVerifier(Path(_openssl_bin()).resolve(),sha(Path(_openssl_bin()).resolve()))
        self.keys=folder(self.root/"keys");self.secret="only-disposable-287-secret";self.pw="only-disposable-287-browser"
        identities={n:ids.generate(self.keys/n,n,self.crypto,self.secret) for n in ids.ROLES}
        self.pin=identities["root"]["spki_sha256"];self.root_public=self.keys/"root"/"public.json"
        anchor=ids.installed_anchor(self.root_public,self.pin);initial={};ev={};cf={};lane_doc={};used=set()
        def new_port():
            while True:
                v=port()
                if v not in used:used.add(v);return v
        natives=make_test_pair(folder(self.root/"native-tls"),openssl=str(self.crypto.path));self.native_port=new_port()
        for n in ("cloud","pc"):
            self.browser[n]=make_test_pair(folder(self.root/(n+"-browser")),openssl=str(self.crypto.path))[0]
            self.lanes[n]=make_test_pair(folder(self.root/(n+"-signed")),openssl=str(self.crypto.path))
            self.ports[n]={"peer":new_port(),"browser":new_port()}
        # Actual preparation replays the cold pair, checks the immutable inspection projection,
        # and independently constructs each candidate. Never hand-create ready markers.
        for n in ("pc","cloud"):
            peer=cap.OTHER[n];browser=self.browser[n];signed=self.lanes[n][0];send=self.lanes[peer][1]
            local_native=natives[0 if n=="cloud" else 1]
            files=self.files[n]={"state":self.root/(n+"-ready"),"floor":self.root/(n+"-floor")/"native.floor",
                "witness":self.root/(n+"-witness")/"local.db","receipt":self.root/(n+"-native-receipt")/"peer.db",
                "ledger":folder(self.root/(n+"-signed-receipt"))/"ledger.db","ledger_floor":folder(self.root/(n+"-signed-floor"))/"floor.db"}
            spec=NodeSpec(files["state"],files["floor"],files["witness"],Path(browser["cert"]),Path(browser["key"]),self.pair,n,self.ports[n]["browser"])
            copied=cap._paths(self.cold[n],n,self.cold[n]/"qq" if n=="cloud" else None);original=self.retired[n]
            config={"node":n,"legacy":{k:str(original[k]) for k in ("business","sync")}}
            config["legacy"].update({"cold_"+k:str(copied[n+"/"+k]) for k in ("business","sync")})
            if n=="cloud":config["qq"]={"files":{k:str(original[k]) for k in cap.QQ},"cold":{k:str(copied["qq/"+k]) for k in cap.QQ}}
            rf=self.manifests[n]
            confighash=cf[n]=digest({"test_only":True,"release":self.release,"config":config,"paths":{k:str(v) for k,v in files.items()},
                                     "browser":self.ports[n]["browser"],"native":self.native_port,"signed":self.ports[n]["peer"]})
            g=LegacyPathFence.from_manifest(rf,expected_sha256=sha(rf),node=n,pair=self.pair,epoch=self.epoch,profile="synthetic")
            with HeldLegacy(config,self.review["file_hashes"],original) as held:
                def fence():g.check();held.check()
                kwargs=dict(spec=spec,receipt=files["receipt"],cloud=self.cold["cloud"],pc=self.cold["pc"],selection_file=self.sel,
                    manifest_file=self.conversion,inspection_floor=self.floor,review=self.review,config_hash=confighash,
                    retirement=sha(rf),epoch=self.epoch,fence=fence)
                plan=prep._assemble(**kwargs,confirmation=None,apply=False)
                self.assertFalse(plan["started"]);self.assertFalse(spec.state.exists())
                with self.assertRaisesRegex(ValueError,"confirmation"):
                    prep._assemble(**kwargs,confirmation="d"*64,apply=True)
                self.assertFalse(spec.state.exists())
                result=prep._assemble(**kwargs,confirmation=plan["plan_sha256"],apply=True)
                self.assertTrue(result["prepared"]);self.assertFalse(result["started"])
                proof=prep.verify_prepared(spec.state,self.review,confighash,sha(rf));self.assertEqual(proof,result["proof_sha256"])
                path=validate_existing(spec);w=ComponentExternalWitness(path.witness,self.pair)
                with closing(WitnessBoundStore(path.data,path.floor,pair=self.pair,node=n,witness=w)) as st:
                    from amadeus.web_component_operator_entry import check_initial
                    check_initial(st,self.review);initial[n]=native_snapshot(st,w,self.epoch)
            ev[n]=digest({"cold":self.review,"proof":proof,"retirement":sha(rf),"release":self.release,"config":confighash})
            lane_doc[n]={"ca_pin":certificate_id(signed["ca"]),"server_pin":certificate_id(signed["cert"]),"client_pin":certificate_id(self.lanes[n][1]["cert"])}
            self.configs[n]={"format":"synthetic-joint-287-only","node":n,"pair":self.pair,"epoch":self.epoch,"config":config,
                "config_sha256":confighash,"evidence_sha256":ev[n],"files":{k:str(v) for k,v in files.items()},"retirement":str(rf),
                "retirement_sha256":sha(rf),"review":self.review,"browser":{k:str(v) for k,v in browser.items()},"ports":self.ports[n],
                "peer_port":self.ports[peer]["peer"],"native_port":self.native_port,"native":{k:str(v) for k,v in local_native.items()},
                "server_lane":{k:str(v) for k,v in signed.items()},"client_lane":{k:str(v) for k,v in send.items()},
                "proof":proof,"openssl":str(self.crypto.path),"openssl_sha256":self.crypto.sha,"root_pin":self.pin,"release_sha256":self.release}
        now=d._now();e={"format":d.FORMAT,"purpose":d.PURPOSE,"root":anchor.authority,"pair":self.pair,"epoch":self.epoch,
            "roles":{n:{"domain":identities[n]["domain"],"authority":identities[n]["authority"],"key":identities[n]["public_key"]} for n in ("owner","cloud","pc")},
            "lanes":lane_doc,"initial":initial,"from_ms":now-10000,"until_ms":now+3600000}
        def sign(kind,p,en=None):
            return ids.sign_proposal(kind,p,self.keys/("root" if kind=="enrollment" else "owner"),self.crypto,lambda:self.secret,
                        ids.preview(kind,p)["confirm_sha256"],trusted_root=self.root_public,root_pin=self.pin,enrollment=en)
        en=sign("enrollment",e);grant={"format":d.FORMAT,"purpose":d.PURPOSE,"enrollment":a.digest(en),"pair":self.pair,"epoch":self.epoch,
             "approval":uid(),"scope":d.SCOPE,"risk_text":RISK_STATEMENT,"config_sha256":cf,"evidence_sha256":ev,
             "from_ms":now-1000,"until_ms":now+3600000,"channels":[],"migration":False}
        signed=sign("boot-grant",grant,en);profile=d.FormalDualProfile(anchor,en,signed,self.crypto);profile.validate()
        put(self.root/"enrollment.json",en);put(self.root/"grant.json",signed)
        for n in ("pc","cloud"):
            cfg=self.configs[n];p=self.cfg_file[n]=put(self.root/(n+"-joint.json"),cfg);f=self.files[n]
            g=LegacyPathFence.from_manifest(self.manifests[n],expected_sha256=sha(self.manifests[n]),node=n,pair=self.pair,epoch=self.epoch,profile="synthetic")
            with HeldLegacy(cfg["config"],self.review["file_hashes"],self.retired[n]) as held:
                def fence():g.check();held.check()
                w=ComponentExternalWitness(f["witness"],self.pair)
                with closing(WitnessBoundStore(f["state"]/"native.db",f["floor"],pair=self.pair,node=n,witness=w)) as st:
                    d.FormalPeerLedger.provision(f["ledger"],f["ledger_floor"],profile=profile,node=n,store=st,witness=w,
                        config_sha256=cf[n],evidence_sha256=ev[n],fence_check=fence)
    def start_node(self,n):
        ch=Child([sys.executable,"-I","-S","-B",str(Path(__file__).resolve()),"fixture-worker",str(self.root),n],self.slot)
        self.addCleanup(ch.close);info=ch.read();self.assertEqual(info["state"],"cold_closed",info)
        self.assertEqual(info["source"],self.release);self.assertFalse(info["browser"])
        self.assertNotEqual(info["pid"],os.getpid())
        with socket.socket() as s:s.settimeout(1);self.assertNotEqual(s.connect_ex(("127.0.0.1",self.ports[n]["browser"])),0)
        return ch
    def complete_sync(self,pc,cloud):
        for _ in range(8):
            result=pc.send("ADVANCE")
            self.assertNotIn("fatal",result,result)
            if result.get("ready") and cloud.send("STATUS").get("ready"):return
        self.fail("no fresh peer convergence: "+str(result))
    def get_browser(self,n):
        p=self.ports[n]["browser"];b=Browser(SimpleNamespace(origin="https://127.0.0.1:"+str(p),server_port=p),self.browser[n]["ca"])
        self.assertEqual(b.post("login",{"password":self.pw,"device_name":"synthetic-joint-287"})[0],200)
        return b
    def get(self,b,path):
        from http.client import HTTPSConnection
        with closing(HTTPSConnection("127.0.0.1",b.server.server_port,context=b.ssl,timeout=10)) as conn:
            conn.request("GET",path,headers=b.headers)
            with conn.getresponse() as resp:return resp.status,resp.read()
    def agendas(self,b):
        status,body=self.get(b,"/api/state");self.assertEqual(status,200,body);return json.loads(body)["agenda"]
    def check_lifecycle(self):
        self.cold_pair();self.selection();self.retire();self.candidate_pair()
        cloud=self.start_node("cloud");pc=self.start_node("pc");self.assertNotEqual(cloud.p.pid,pc.p.pid)
        self.complete_sync(pc,cloud);bc,bp=self.get_browser("cloud"),self.get_browser("pc")
        for b in (bc,bp):
            self.assertEqual(self.get(b,"/")[0],200);self.assertIn(self.agenda,[x["id"] for x in self.agendas(b)])
            self.assertNotIn(self.dead,[x["id"] for x in self.agendas(b)])
            info=json.loads(self.get(b,"/api/state")[1]);self.assertEqual(len(info["messages"]),2)
            self.assertTrue(all(x["role"]=="user" for x in info["messages"]))
            self.assertEqual(b.post("live/memory/query",{"query":"SYNTHETIC 287"})[0],200)
        self.assertEqual(self.get(bp,"/live.css"),self.get(bc,"/live.css"))
        status,reply=bp.post("current76/new",{"op_id":uid(),"text":"合成新用户消息287","confirm_current_text":True})
        self.assertEqual(status,200,reply);self.assertEqual(bp.post("current76/show",{"turn":reply["turn"]})[0],200)
        self.complete_sync(pc,cloud)
        self.assertIn("合成新用户消息287",str(json.loads(self.get(bc,"/api/state")[1])))
        self.assertNotEqual(bp.post("current76/speak",{})[0],200)
        pc.p.kill();pc.p.wait(timeout=10);pc.close()
        new=uid();edit={"op_id":new,"title":"SYNTHETIC 287 离线新增日程","date":"2032-03-19"}
        self.assertEqual(bc.post("agenda",edit)[0],200)
        # New PC process remains closed until real signed maintenance transfers that event.
        pc=self.start_node("pc");self.complete_sync(pc,cloud);bp=self.get_browser("pc")
        self.assertIn(new,[x["id"] for x in self.agendas(bp)])
        # PC's acknowledged withdrawal dies before sync. On recovery, fresh peer metadata
        # and native transfer must prevent resurrection and repeat operation duplication.
        self.assertEqual(bp.post("delete",{"id":new,"op_id":uid()})[0],200)
        self.assertNotIn(new,[x["id"] for x in self.agendas(bp)])
        pc.p.kill();pc.p.wait(timeout=10);pc.close()
        pc=self.start_node("pc");self.complete_sync(pc,cloud);bp=self.get_browser("pc")
        for b in (bp,bc):self.assertNotIn(new,[x["id"] for x in self.agendas(b)])
        p=self.src["pc"];p.write_bytes(b"synthetic invalid marker only")
        code,body=self.get(bp,"/api/state");self.assertEqual(code,503);self.assertEqual(json.loads(body),{"error":"operator_unavailable"})
        from amadeus import web_component_cold_capture as cap
        from amadeus.qq_cloud_budget import DailyQQCloudBudget
        for k in cap.QQ:self.assertEqual(sha(self.retired["cloud"][k]),self.cold_hashes["qq/"+k])
        self.assertEqual(DailyQQCloudBudget(self.retired["cloud"]["daily_cloud"],self.owner).status()["used"],1)
        # Stop both processes before temp cleanup. Never resume a writer.
        pc.close();cloud.close()
        self.assertTrue((self.inspection/"INSPECTION_ONLY").is_file())


def fixture_worker(root,node):
    if root.parent!=Path(__import__("tempfile").gettempdir()).resolve() or not root.name.startswith("amadeus-283-287-") or node not in ("pc","cloud"):
        raise ValueError("fixture-only root")
    slot=root/"slot";sys.path.insert(0,str(slot))
    from amadeus import web_component_operator_entry as op,web_component_formal_activation as a,web_component_formal_dual as d
    from amadeus.web_component_operator_binding import HeldLegacy,running_origins
    from amadeus.web_component_operator_services import maintenance,advance,signed_listener
    from amadeus.web_component_legacy_fence283 import LegacyPathFence
    from amadeus.web_component_persistent_host import NodeSpec,WitnessBoundStore,_ServiceLease,validate_existing
    from amadeus.web_component_external_witness import ComponentExternalWitness
    from amadeus.web_memory_component_index import ComponentMemoryIndex
    from amadeus.web_component_synced_host import SyncSpec
    from amadeus.p9_pilot import certificate_id
    from amadeus.web_amf2_runtime import LoopbackModel
    from tools import component_owner_identity280 as ids
    running_origins(slot)
    cfg=json.loads((root/(node+"-joint.json")).read_bytes())
    if cfg["format"]!="synthetic-joint-287-only" or cfg["node"]!=node:raise ValueError("fixture-only config")
    def out(o):print(json.dumps(o),flush=True)
    def inside(v):
        p=Path(v)
        if root not in p.parents or p.resolve()!=p:raise ValueError("fixture path escape")
        return p
    f={k:inside(v) for k,v in cfg["files"].items()};native=cfg["native"];browser=cfg["browser"]
    for lane in (cfg["server_lane"],cfg["client_lane"],native,browser):
        for k in ("ca","key","cert"):inside(lane[k])
    pair,epoch=cfg["pair"],cfg["epoch"];peer="pc" if node=="cloud" else "cloud"
    crypto=a.OpenSSLVerifier(cfg["openssl"],cfg["openssl_sha256"])
    en=json.loads((root/"enrollment.json").read_bytes());grant=json.loads((root/"grant.json").read_bytes())
    anchor=ids.installed_anchor(root/"keys"/"root"/"public.json",cfg["root_pin"])
    p=d.FormalDualProfile(anchor,en,grant,crypto);e,gg,_=p.validate()
    retirement=LegacyPathFence.from_manifest(inside(cfg["retirement"]),expected_sha256=cfg["retirement_sha256"],node=node,pair=pair,epoch=epoch,profile="synthetic")
    paths=retirement.retired_files()
    s=validate_existing(NodeSpec(f["state"],f["floor"],f["witness"],inside(browser["cert"]),inside(browser["key"]),pair,node,cfg["ports"]["browser"]))
    # Initial replay projection was verified before signed peer-ledger provisioning.
    # Node-only disposable key. It NEVER reads environment or user credentials.
    signer=ids.EncryptedIdentitySigner(root/"keys"/node,node,e["roles"][node]["key"],crypto,lambda:"only-disposable-287-secret")
    class Local(LoopbackModel):
        def __init__(self):self.model="local-fixture:287"
        def weights(self):return "c"*64
        def generate(self,ctx,prompt,cancel,*,history_ticket):
            if self.weights()!=history_ticket:raise ValueError("fixture ticket mismatch")
            return "了解した。｜收到这条合成消息。"
    with ExitStack() as st:
        held=st.enter_context(HeldLegacy(cfg["config"],cfg["review"]["file_hashes"],paths));lease=st.enter_context(_ServiceLease(s.state))
        def fence():retirement.check();held.check();lease.check()
        witness=ComponentExternalWitness(s.witness,pair)
        store=WitnessBoundStore(s.data,s.floor,pair=pair,node=node,witness=witness);st.callback(store.close)
        ledger=d.FormalPeerLedger.open(f["ledger"],f["ledger_floor"],profile=p,node=node)
        gate=d.FormalDualGate(store,witness,ledger,p,node_config_sha256=cfg["config_sha256"],prepared_evidence_sha256=cfg["evidence_sha256"],signer=signer,fence_check=fence);st.callback(gate.close)
        native_spec=SyncSpec(pair,node,peer,f["receipt"],Path(native["ca"]),Path(native["cert"]),Path(native["key"]),certificate_id(native["cert"]),native["peer_sha256"],cfg["native_port"])
        lane=st.enter_context(maintenance(native_spec,s,gate,lease))
        listener=signed_listener(gate,cfg["server_lane"],cfg["ports"]["peer"]);st.callback(listener.server_close)
        t=Thread(target=listener.serve_forever,kwargs={"poll_interval":.05},daemon=True);t.start();st.callback(lambda:(listener.shutdown(),t.join(4)))
        browser=None
        out({"state":"cold_closed","browser":False,"source":cfg["release_sha256"],"pid":os.getpid()})
        for cmd in sys.stdin:
            cmd=cmd.strip()
            if cmd=="STOP":return 0
            try:
                if cmd=="ADVANCE":advance(gate,cfg["peer_port"],cfg["client_lane"],lane)
                elif cmd!="STATUS":raise ValueError("unexpected fixture command")
                try:gate.require_ready()
                except ValueError as e:
                    out({"ready":False,"code":str(e)});continue
                if browser is None:
                    idx=ComponentMemoryIndex(s.index,store);st.callback(idx.close)
                    browser=st.enter_context(op.internal_browser(s,"only-disposable-287-browser",store,idx,witness,gate,Local(),allow_text=True))
                out({"ready":True})
            except (OSError,ValueError) as e:out({"fatal":str(e)})
    return 0


def fixture_suite(root,case):
    if root.parent!=Path(__import__("tempfile").gettempdir()).resolve() or not root.name.startswith("amadeus-283-287-") or case not in ("retirement","lifecycle"):
        raise ValueError("fixture-only root")
    slot=root/"slot";sys.path.insert(0,str(slot))
    h=Joint287();h.root=root;h.slot=slot;h.release=FROZEN301
    h.epoch,h.approval,h.freeze=uid(),uid(),uid()
    try:
        if case=="retirement":h.check_retirement()
        else:h.check_lifecycle()
        # The preparation controller may not import today's mutable checkout
        # either; all trusted first-party imports are under the reviewed slot.
        from amadeus.web_component_operator_binding import running_origins
        running_origins(slot)
    finally:h.doCleanups()
    print(json.dumps({"verified":case,"release":FROZEN301}),flush=True)
    return 0


if __name__=="__main__":
    if len(sys.argv)==4 and sys.argv[1]=="fixture-worker":raise SystemExit(fixture_worker(Path(sys.argv[2]),sys.argv[3]))
    if len(sys.argv)==4 and sys.argv[1]=="fixture-suite":raise SystemExit(fixture_suite(Path(sys.argv[2]),sys.argv[3]))
    unittest.main()
