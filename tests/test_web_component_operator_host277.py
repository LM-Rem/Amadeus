"""#277 real two-process fixture operator startup, no production records."""
from contextlib import closing
from copy import deepcopy
from hashlib import sha256
from http.client import HTTPSConnection
from pathlib import Path
from queue import Queue,Empty
from tempfile import TemporaryDirectory
from threading import Thread
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch
from uuid import uuid4
import json,os,shutil,sqlite3,subprocess,sys

from amadeus.web_component_operator_host import (FORMAT,ROOT_MARKER,LEGACY_MARKER,QQ_FIELDS,parse_config,
    freeze_fixture,legacy_fixture_writer,prepare_operator,formal_plan,require_formal_start)
from amadeus.web_component_persistent_host import MARKER,FORMAT as READY
from amadeus.web_component_external_witness import ComponentExternalWitness
from amadeus.web_memory_component_store import ComponentStore
from amadeus.web_memory_component_index import ComponentMemoryIndex
from amadeus.web_component_transport import PeerReceipt
from amadeus.p9_pilot import certificate_id
from amadeus.qq_channel import QQInbox
from amadeus.qq_core import QQConversation,_event_op
from amadeus.qq_proactive import QQProactiveOutbox,Policy
from amadeus.qq_cloud_budget import DailyQQCloudBudget
from research.clients.web_tls_fixture import make_test_pair
from research.clients.web_amf2_runtime213 import Browser

PW="fixture-operator-277-password"
OWNER="synthetic-owner-277"
def uid():return str(uuid4())
def protected(p):
    if os.name=="posix":p.chmod(0o600)
    return p
def write(p,obj):
    p.write_text(json.dumps(obj,ensure_ascii=True),encoding="utf8")
    return protected(p)
def sha(p):return sha256(p.read_bytes()).hexdigest()
def make_sql(p,tag):
    with closing(sqlite3.connect(p)) as db,db:
        db.execute("CREATE TABLE fixture(value TEXT)")
        db.execute("INSERT INTO fixture VALUES(?)",(tag,))
    return protected(p)


class Operator277(TestCase):
    def setUp(self):
        self.root=Path(self.enterContext(TemporaryDirectory(prefix="amadeus-277-"))).resolve()
        self.pair,self.epoch=uid(),uid()
        write(self.root/ROOT_MARKER,{"format":FORMAT,"pair":self.pair,"epoch":self.epoch,"purpose":"synthetic-only"})
        browser,peer,wdir=[self.root/x for x in ("browser","peer","witness")]
        for p in (browser,peer,wdir):p.mkdir(mode=0o700)
        self.browser_cfg,_=make_test_pair(browser)
        cloud,pc=make_test_pair(peer);self.tls={"cloud":cloud,"pc":pc}
        for x in (self.browser_cfg,cloud,pc):protected(x["key"])
        self.witness=wdir/"external.db"
        self.configs={};self.paths={};self.qq_files={};self.legacy_files={}
        stores=[]
        release=self.root/"fixture-release.zip";release.write_bytes(b"fixed synthetic candidate bytes")
        protected(release)
        try:
            for role in ("cloud","pc"):
                state,floor,receipt,old,cold=[self.root/(role+"-"+x) for x in ("state","floor","receipt","legacy","cold")]
                for d in (state,floor,receipt,old,cold):d.mkdir(mode=0o700)
                (state/"admin").mkdir(mode=0o700)
                floor=floor/"native.floor";receipt=receipt/"peer.db"
                s=ComponentStore.initialize(state/"native.db",floor,pair=self.pair,node=role);stores.append(s)
                idx=ComponentMemoryIndex.initialize(state/"search.db",s);idx.close();PeerReceipt.initialize(receipt,s)
                write(state/MARKER,{"format":READY,"pair":self.pair,"node":role,"purpose":"synthetic-fixture"})
                for f in (state/"native.db",state/"search.db",floor,receipt):protected(f)
                orig={k:make_sql(old/(k+".db"),"synthetic old "+k) for k in ("business","sync")}
                copies={k:protected(Path(shutil.copyfile(v,cold/v.name))) for k,v in orig.items()}
                qq=None
                if role=="cloud":
                    qdir=old/"qq";qdir.mkdir(mode=0o700)
                    paths={k:qdir/(k+".db") for k in QQ_FIELDS}
                    QQInbox.initialize(paths["inbox"],OWNER)
                    QQConversation.initialize(paths["dialogue"],owner_id=OWNER)
                    policy=Policy(daily_cap=16,quiet_start=None,quiet_end=None,cooldown_seconds=0)
                    out=QQProactiveOutbox(paths["proactive"],OWNER,policy=policy);out.set_enabled(OWNER,True)
                    DailyQQCloudBudget.initialize(paths["daily_cloud"],OWNER,"qwen-flash","llm-fixture277",16)
                    budget=DailyQQCloudBudget(paths["daily_cloud"],OWNER)
                    budget.debit("reply:fixture-old-spent","qwen-flash","llm-fixture277.cn-beijing.maas.aliyuncs.com",
                                 "/compatible-mode/v1/chat/completions")
                    legacy=QQConversation(None,paths["dialogue"],owner_id=OWNER)
                    op=_event_op(OWNER,"old-message");legacy._reserve(op);legacy._mark(op,"done")
                    for f in paths.values():protected(f)
                    qcopies={k:protected(Path(shutil.copyfile(v,cold/v.name))) for k,v in paths.items()}
                    self.qq_files=paths
                    qq={"policy":"preserve-held-no-send","files":{k:str(v) for k,v in paths.items()},
                        "cold":{k:str(v) for k,v in qcopies.items()}}
                lt=self.tls[role]
                mf=self.root/(role+"-selection.json")
                sel={"policy":"all_eligible","classification_sha256":"a"*64,"selection_sha256":"b"*64}
                write(mf,{"purpose":"synthetic-only",**sel})
                self.legacy_files[role]=orig
                cfg={"format":FORMAT,"purpose":"synthetic-fixture","pair":self.pair,"epoch":self.epoch,"node":role,
                     "platform":"windows" if os.name=="nt" else "linux","fixture_root":str(self.root),
                     "witness_mode":"dual-node-mutual",
                     "target":{"state":str(state),"floor":str(floor),"witness":str(self.witness),
                               "browser_cert":str(self.browser_cfg["cert"]),"browser_key":str(self.browser_cfg["key"]),
                               "browser_port":0},
                     "sync":{"receipt":str(receipt),"ca":str(lt["ca"]),"cert":str(lt["cert"]),"key":str(lt["key"]),
                             "local_pin":certificate_id(lt["cert"]),"peer_pin":lt["peer_sha256"],
                             "port":0 if role=="cloud" else 12443,"poll_seconds":None},
                     "legacy":{"directory":str(old),"business":str(orig["business"]),"sync":str(orig["sync"]),
                               "cold_business":str(copies["business"]),"cold_sync":str(copies["sync"]),"freeze":str(old/LEGACY_MARKER)},
                     "qq":qq,"release":{"artifact":str(release),"sha256":sha(release)},
                     "capabilities":{"llm":{"kind":"fixture","model":None},"speech":{"kind":"disabled","voice":None},
                       "asr":{"kind":"disabled","model":None},"vision":{"kind":"disabled"},
                       "avatar":{"kind":"disabled","path":None,"sha256":None},
                       "memory":{"planner":False,"summary":False,"semantic":False,"token_meter":False}},
                     "selection":{**sel,"manifest":str(mf)},"activation":None}
                self.configs[role]=cfg
                self.paths[role]=write(self.root/(role+".json"),cfg)
            ComponentExternalWitness.initialize(self.witness,stores);protected(self.witness)
        finally:
            for s in stores:s.close()

    def config(self,role):return parse_config(self.configs[role])
    def freeze(self,role):return freeze_fixture(self.config(role),explicit=True)
    def set_port(self,port):
        self.configs["pc"]["sync"]["port"]=port;write(self.paths["pc"],self.configs["pc"])

    def line(self,proc,timeout=30):
        q=Queue();t=Thread(target=lambda:q.put(proc.stdout.readline()),daemon=True);t.start()
        try:line=q.get(timeout=timeout)
        except Empty:self.stop(proc);self.fail("fixture child did not answer")
        if not line:self.fail("fixture child exited")
        return json.loads(line)

    def start(self,role,*,digest=None):
        p=self.paths[role]
        args=[sys.executable,"-B","-X","utf8","-m","amadeus.web_component_operator_host","serve-fixture",
              "--config",str(p),"--plan-digest",digest or prepare_operator(self.config(role)).digest]
        proc=subprocess.Popen(args,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,
                              encoding="utf8",cwd=str(Path(__file__).resolve().parents[1]))
        self.addCleanup(self.stop,proc)
        proc.stdin.write(PW+"\n");proc.stdin.flush()
        info=self.line(proc)
        if not info["ready"]:
            proc.wait(timeout=8);return proc,info,None
        s=SimpleNamespace(origin=info["origin"],server_port=int(info["origin"].rsplit(":",1)[1]))
        return proc,info,Browser(s,self.browser_cfg["ca"])

    @staticmethod
    def stop(proc):
        if proc.poll() is None:
            try:proc.stdin.write("STOP\n");proc.stdin.flush();proc.wait(timeout=10)
            except (BrokenPipeError,subprocess.TimeoutExpired):proc.terminate();proc.wait(timeout=5)
        for h in (proc.stdin,proc.stdout,proc.stderr):
            if h and not h.closed:h.close()

    def cmd(self,proc,cmd):
        proc.stdin.write(cmd+"\n");proc.stdin.flush();return self.line(proc)

    def get(self,b,path):
        with closing(HTTPSConnection("127.0.0.1",b.server.server_port,context=b.ssl,timeout=8)) as conn:
            conn.request("GET",path,headers=b.headers)
            with conn.getresponse() as r:return r.status,r.read()

    def login(self,b):self.assertEqual(b.post("login",{"password":PW,"device_name":"fixture"})[0],200)

    def chat(self,b,text):
        status,obj=b.post("current76/new",{"op_id":uid(),"text":text,"confirm_current_text":True})
        self.assertEqual(status,200,obj)
        return obj["turn"]

    def test_two_independent_cli_processes_fresh_pair_gate_shared_ui_and_qq_unchanged_restart(self):
        before={k:sha(v) for k,v in self.qq_files.items()}
        self.freeze("cloud");self.freeze("pc")
        cloud,c,bc=self.start("cloud")
        self.assertTrue(c["ready"],c);self.assertFalse(c["browserOpen"])
        self.assertEqual(self.get(bc,"/")[0],503)
        self.set_port(c["syncPort"])
        pc,p,bp=self.start("pc")
        self.assertTrue(p["ready"],p);self.assertNotEqual(p["pid"],c["pid"])
        self.assertFalse(p["browserOpen"])
        self.assertEqual(self.get(bp,"/api/state")[0],503)
        answer=self.cmd(pc,"SYNC")
        self.assertTrue(answer["ok"],answer);self.assertTrue(answer["browserOpen"])
        self.assertTrue(self.cmd(cloud,"STATUS")["browserOpen"])
        self.login(bc);self.login(bp)
        for b in (bc,bp):
            self.assertEqual(self.get(b,"/")[0],200)
            code,css=self.get(b,"/live.css")
            self.assertEqual(code,200);self.assertGreater(len(css),100)
        self.chat(bp,"电脑合成原话")
        self.assertTrue(self.cmd(pc,"SYNC")["ok"])
        status,data=self.get(bc,"/api/state")
        self.assertEqual(status,200);self.assertIn("电脑合成原话",str(json.loads(data)))
        self.stop(cloud);self.stop(pc)
        self.assertEqual({k:sha(v) for k,v in self.qq_files.items()},before)
        self.assertEqual(DailyQQCloudBudget(self.qq_files["daily_cloud"],OWNER).status()["used"],1)
        for role in ("pc","cloud"):
            with self.assertRaisesRegex(ValueError,"legacy_fenced"):
                with legacy_fixture_writer(self.config(role)):pass
        cloud,c,bc=self.start("cloud");self.assertFalse(c["browserOpen"])
        self.set_port(c["syncPort"]);pc,p,bp=self.start("pc")
        self.assertFalse(p["browserOpen"])
        self.assertTrue(self.cmd(pc,"SYNC")["browserOpen"])
        self.login(bc);self.assertIn("电脑合成原话",str(json.loads(self.get(bc,"/api/state")[1])))
        self.legacy_files["cloud"]["sync"].write_bytes(b"synthetic-old-writer-drift")
        self.assertEqual(self.get(bc,"/api/state")[0],503)
        self.stop(pc);self.stop(cloud)
        self.assertEqual({k:sha(v) for k,v in self.qq_files.items()},before)

    def test_old_writer_lease_conflict_and_cold_mismatch_no_new_start(self):
        config=self.config("pc")
        with legacy_fixture_writer(config):
            with self.assertRaisesRegex(ValueError,"host_in_use"):self.freeze("pc")
        cold=Path(self.configs["pc"]["legacy"]["cold_sync"])
        original=cold.read_bytes()
        cold.write_bytes(b"bad")
        with self.assertRaisesRegex(ValueError,"cold_snapshot_mismatch"):self.freeze("pc")
        self.assertFalse(Path(self.configs["pc"]["legacy"]["freeze"]).exists())
        cold.write_bytes(original)
        self.freeze("pc")
        plan=prepare_operator(config)
        self.assertFalse(plan.report()["production_allowed"])
        self.legacy_files["pc"]["sync"].write_bytes(b"mutated-old")
        with self.assertRaises(ValueError):prepare_operator(config)

    def test_stale_plan_release_inspection_missing_native_not_created(self):
        self.freeze("cloud")
        plan=prepare_operator(self.config("cloud"))
        raw=self.configs["cloud"]
        release=Path(raw["release"]["artifact"]);old=release.read_bytes();release.write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError,"release_changed"):prepare_operator(self.config("cloud"))
        release.write_bytes(old)
        state=Path(raw["target"]["state"])
        (state/"INSPECTION_ONLY").touch()
        with self.assertRaisesRegex(ValueError,"inspection_only"):prepare_operator(self.config("cloud"))
        (state/"INSPECTION_ONLY").unlink()
        data=state/"native.db";hidden=state/"hidden.db";data.rename(hidden)
        try:
            with self.assertRaises(ValueError):prepare_operator(self.config("cloud"))
            self.assertFalse(data.exists())
        finally:hidden.rename(data)
        # A different configured endpoint has a different exact approval digest.
        raw["target"]["browser_port"]=18883;write(self.paths["cloud"],raw)
        proc,info,_=self.start("cloud",digest=plan.digest)
        self.assertFalse(info["ready"]);self.assertEqual(info["code"],"operator_plan_stale")

    def test_formal_config_plan_pure_no_actual_approval_or_secret_paths(self):
        cfg=deepcopy(self.configs["cloud"])
        cfg.update(purpose="formal-plan",platform="linux",fixture_root=None)
        for part in ("target","sync","legacy","release"):
            for k,v in cfg[part].items():
                if type(v) is str and k not in ("local_pin","peer_pin","sha256"):
                    cfg[part][k]="/never-open-fixture/"+part+"/"+k
        for group in ("files","cold"):
            for k in QQ_FIELDS:cfg["qq"][group][k]="/never-open-fixture/qq/"+group+"/"+k
        cfg["target"]["browser_port"]=18443;cfg["sync"]["port"]=18444
        cfg["target"]["floor"]="/never-open-fixture/floor/native.floor"
        cfg["target"]["witness"]="/never-open-fixture/witness/dual.db"
        cfg["sync"]["receipt"]="/never-open-fixture/receipt/peer.db"
        cfg["selection"]={"policy":"all_eligible","classification_sha256":None,"selection_sha256":None,"manifest":None}
        cfg["activation"]={k:"/never-open-fixture/"+k for k in ("record","cold_backup_manifest","peer_readiness","old_writer_proof")}
        caps=cfg["capabilities"]
        caps["llm"]={"kind":"pc-bridge","model":"gemma4:12b-it-q4_K_M"}
        caps["speech"]={"kind":"pc-bridge-voice","voice":"kurisu"}
        caps["asr"]={"kind":"pc-bridge-sensevoice","model":"sensevoice-int8"}
        caps["avatar"]={"kind":"local-pinned","path":"/never-open-fixture/role.av86","sha256":"c"*64}
        caps["memory"]["semantic"]=True
        config=parse_config(cfg)
        with patch("amadeus.web_component_operator_host._regular",side_effect=AssertionError("configured file must not open")):
            out=formal_plan(config)
            self.assertFalse(out["production_allowed"]);self.assertFalse(out["selection_actual_verified"])
            self.assertEqual(out["selection_policy"],"all_eligible")
            self.assertTrue(out["cold_boot_fresh_peer_required"])
            self.assertEqual(out["speech_kind"],"pc-bridge-voice")
            with self.assertRaisesRegex(ValueError,"actual_activation_not_authorized"):require_formal_start(config)
        f=write(self.root/"formal.json",cfg)
        r=subprocess.run([sys.executable,"-B","-X","utf8","-m","amadeus.web_component_operator_host",
                          "formal-start","--config",str(f)],input="",capture_output=True,text=True,encoding="utf8",timeout=15)
        self.assertNotEqual(r.returncode,0)
        self.assertEqual(json.loads(r.stdout)["code"],"operator_actual_activation_not_authorized")

    def test_wrong_peer_pin_never_admits_new_browsers_and_no_legacy_resume(self):
        self.freeze("cloud");self.freeze("pc")
        cloud,c,bc=self.start("cloud");self.set_port(c["syncPort"])
        self.configs["pc"]["sync"]["peer_pin"]="ab"*32;write(self.paths["pc"],self.configs["pc"])
        pc,p,bp=self.start("pc")
        self.assertTrue(p["ready"],p)
        reply=self.cmd(pc,"SYNC")
        self.assertFalse(reply["ok"]);self.assertEqual(reply["code"],"sync_tls_denied")
        for b in (bp,bc):self.assertEqual(self.get(b,"/")[0],503)
        self.stop(pc);self.stop(cloud)
        for role in ("pc","cloud"):
            self.assertTrue(Path(self.configs[role]["legacy"]["freeze"]).is_file())

    def test_config_fixture_rejects_real_routes_scope_escape_and_selection_forgery(self):
        cfg=deepcopy(self.configs["pc"]);cfg["capabilities"]["llm"]={"kind":"pc-local","model":"gemma4:12b"}
        with self.assertRaisesRegex(ValueError,"fixture_real_backend_denied"):parse_config(cfg)
        cfg=deepcopy(self.configs["pc"]);cfg["selection"]["policy"]="none"
        with self.assertRaisesRegex(ValueError,"selection_policy"):parse_config(cfg)
        cfg=deepcopy(self.configs["pc"]);cfg["target"]["browser_key"]=str(self.root.parent/"cannot-read-key")
        with self.assertRaisesRegex(ValueError,"fixture_path_escape"):freeze_fixture(parse_config(cfg),explicit=True)
        self.freeze("pc")
        mf=Path(self.configs["pc"]["selection"]["manifest"])
        obj=json.loads(mf.read_bytes());obj["selection_sha256"]="c"*64;write(mf,obj)
        with self.assertRaisesRegex(ValueError,"fixture_selection_mismatch"):prepare_operator(self.config("pc"))
