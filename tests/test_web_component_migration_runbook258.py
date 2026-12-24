"""Only owned synthetic #145 stores and #252 cold copies; never execute plan commands."""
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from hashlib import sha256
from shutil import copyfile
from uuid import uuid4
from unittest import TestCase
from copy import deepcopy
import json,os,subprocess,sys
from amadeus import web_component_migration_runbook as run
from amadeus.web_component_offline_migration import MARKER,FORMAT as SHADOW,SELECTION,Selection,convert
from amadeus.web_memory_preflight import inspect_local,TZ
from amadeus.qq_channel import QQInbox
from amadeus.qq_core import QQConversation
from amadeus.qq_cloud_budget import DailyQQCloudBudget
from amadeus.qq_proactive import QQProactiveOutbox,Policy
from research.clients.web_amf2_migration145 import create_fixture

def uid():return str(uuid4())
def h(p):return sha256(p.read_bytes()).hexdigest()
def put(p,o):
    p.write_text(json.dumps(o,ensure_ascii=False),encoding="utf8")
    if os.name=="posix":p.chmod(0o600)
def cp(a,b):
    copyfile(a,b)
    if os.name=="posix":b.chmod(0o600)
class Runbook258(TestCase):
    def setUp(self):
        self.root=Path(self.enterContext(TemporaryDirectory())).resolve();self.f=create_fixture(self.root/"fixture");self.addCleanup(self.f.stop)
        self.day=datetime(2030,1,1,12,tzinfo=TZ);self.q=self.root/"qq";self.q.mkdir(mode=0o700);owner="fixture-owner"
        QQInbox.initialize(self.q/"qq_inbox.sqlite3",owner)
        QQConversation.initialize(self.q/"qq_dialogue.sqlite3",owner_id=owner)
        QQProactiveOutbox(self.q/"qq_proactive.sqlite3",owner,clock=self.day.timestamp,
                         policy=Policy(daily_cap=16,quiet_start=None,quiet_end=None,cooldown_seconds=0))
        DailyQQCloudBudget.initialize(self.q/"qq_cloud_daily.sqlite3",owner,"qwen-flash","llm-legacy258",16)
        self.b=DailyQQCloudBudget(self.q/"qq_cloud_daily.sqlite3",owner,self.day.timestamp)
        self.b.debit("old:1","qwen-flash","llm-legacy258.cn-beijing.maas.aliyuncs.com","/compatible-mode/v1/chat/completions")
        self.selected=uid();self.f.pc.state("chat",{"op_id":self.selected,"text":"真实合成普通原话"})
        self.unselected=uid();self.f.cloud.state("chat",{"op_id":self.unselected,"text":"合成排除这一句"})
        self.agenda=uid();self.f.cloud.state("agenda",{"op_id":self.agenda,"title":"合成日程","date":"2030-02-01"})
        self.f.settle()
        self.dep=uid();self.f.cloud.state("chat",{"op_id":self.dep,"text":"合成日程是几日？"})
        self.added=uid();self.f.cloud.state("chat",{"op_id":self.added,"text":"新合成原话"})
        self.plan={"format":run.FORMAT,"baseline":self.snap(1000),"reviews":[]}
    def snap(self,t,*,stopped=False,roots=None,q=None):
        roots=roots or {n:self.f.root/"legacy"/n for n in ("pc","cloud")}
        o={"capture":uid(),"at_ms":t,"scope":"synthetic-only"}
        for n in ("cloud","pc"):
            o[n]=inspect_local(roots[n],n,qq_root=(q or self.q) if n=="cloud" else None,now=self.day)
        if stopped:o["stopped"]=dict.fromkeys(run._STOPPED,True)
        return o
    def approve(self,scope,plan=None):
        p=plan if plan is not None else self.plan;r=run.build_plan(p)
        self.assertEqual(r["next_scope"],scope)
        self.assertEqual(r["commands"],[])
        p["reviews"].append({"scope":scope,"decision":uid(),"for_digest":r["required_review_digest"]})
        r=run.build_plan(p);self.assertTrue(r["commands"]);self.assertFalse(r["actual_authorization_verified"])
        self.assertFalse(r["production_cutover_allowed"]);self.assertEqual(r["executed_commands"],0)
        return r
    def hashes(self):
        return {p.name+str(p.parent):h(p) for d in (self.f.root/"legacy"/"pc",self.f.root/"legacy"/"cloud",self.q)
                for p in d.iterdir() if p.is_file()}
    def aligned(self):
        self.approve("align_sync");self.f.settle();self.plan["aligned"]=self.snap(2000)
    def frozen(self):
        self.aligned();self.approve("freeze_old");self.f.stop();self.plan["frozen"]=self.snap(3000,stopped=True)
    def cold(self):
        self.frozen();self.approve("cold_backup")
        self.cold_approval=uid();self.cold_dirs={};hashes={};manifests={}
        for n in ("cloud","pc"):
            d=self.root/("cold-"+n);d.mkdir(mode=0o700);self.cold_dirs[n]=d
            files={}
            for label,name in (("business",n+".db"),("sync",n+".db.sync.sqlite3")):
                a=self.f.root/"legacy"/n/name;cp(a,d/name);files[label]=h(d/name);hashes[n+"/"+label]={"source":h(a),"copy":h(d/name)}
            put(d/MARKER,{"format":SHADOW,"purpose":"operator-approved-cold-backup","approval":self.cold_approval,"node":n,
                          "identity":self.f.expected[n],"stopped":True,"files":files})
            manifests[n]=h(d/MARKER)
        qdir=self.root/"qq-cold";qdir.mkdir(mode=0o700)
        for n in run.QQ:
            name="qq_"+n+".sqlite3" if n!="daily_cloud" else "qq_cloud_daily.sqlite3"
            cp(self.q/name,qdir/name);hashes["qq/"+n]={"source":h(self.q/name),"copy":h(qdir/name)}
        self.plan["backup"]={"snapshot":self.snap(4000,stopped=True,roots=self.cold_dirs,q=qdir),"matched_files":hashes,
                            "cold_approval":self.cold_approval,"manifests":manifests,"private_backup_verified":True,
                            "ancillary_preserved":True,"no_credential_export":True}
    def classify(self):
        self.cold();self.approve("inspect_shadow")
        self.plan["classification"]=run.classification(self.cold_dirs["cloud"],self.cold_dirs["pc"],self.cold_approval)
        return self.plan["classification"]
    def policy(self,c,strategy="all_eligible",include=(),exclude=()):
        return {"format":run.POLICY,"approval":self.cold_approval,"decision":uid(),"proof_digest":c["proof_digest"],"strategy":strategy,
                "included_user_ops":list(include),"excluded_user_ops":list(exclude)}
    def test_running_reports_and_independent_reviews_never_touch_services(self):
        before=self.hashes();r=run.build_plan(self.plan)
        self.assertEqual(r["baseline"]["unconfirmed_cloud"],2);self.assertEqual(r["baseline"]["cloud_used"],1)
        self.assertFalse(self.f.stopped);self.assertFalse(r["production_cutover_allowed"])
        self.assertEqual(r["commands"],[]) # no granted sync
        r=self.approve("align_sync");self.assertTrue(any("--sync-check" in x for x in r["commands"]))
        self.assertFalse(any("systemctl stop" in x for x in r["commands"]))
        self.assertEqual(before,self.hashes());self.assertFalse(self.f.stopped)
        self.plan["aligned"]=self.snap(2000)
        with self.assertRaisesRegex(ValueError,"watermarks_not_aligned_after_sync"):run.build_plan(self.plan)
        self.assertFalse(self.f.stopped);self.assertEqual(before,self.hashes())
    def test_out_of_order_and_changed_metadata_evidence_denied(self):
        x=deepcopy(self.plan);x["aligned"]=self.snap(2000)
        with self.assertRaisesRegex(ValueError,"out_of_order"):run.build_plan(x)
        self.approve("align_sync")
        x=deepcopy(self.plan);x["baseline"]["capture"]=uid()
        with self.assertRaisesRegex(ValueError,"review_evidence_changed"):run.build_plan(x)
        x=deepcopy(self.plan);x["reviews"][0]["scope"]="activate_production"
        with self.assertRaisesRegex(ValueError,"unsupported_or_activation"):run.build_plan(x)
        x=deepcopy(self.plan);x["aligned"]=deepcopy(x["baseline"])
        with self.assertRaisesRegex(ValueError,"fresh_metadata"):run.build_plan(x)
    def test_freeze_wrong_watermark_and_unknown_old_writer_or_qq_rejected(self):
        self.aligned();r=self.approve("freeze_old")
        self.assertTrue(any("systemctl stop amadeus-daily79.service" in x for x in r["commands"]))
        self.assertFalse(any("qq_control165 disable " in x for x in r["commands"]))
        self.f.stop();self.plan["frozen"]=self.snap(3000,stopped=True)
        x=deepcopy(self.plan);x["frozen"]["stopped"]["all_qq_writers"]=False
        with self.assertRaisesRegex(ValueError,"all_old_writers"):run.build_plan(x)
        x=deepcopy(self.plan);x["frozen"]["cloud"]["pair"]["watermarks"]["revision"]+=1
        with self.assertRaisesRegex(ValueError,"watermarks_changed_after_alignment"):run.build_plan(x)
        x=deepcopy(self.plan);x["frozen"]["cloud"]["qq"]["inbox"]["counts"]["claimed"]=1
        with self.assertRaisesRegex(ValueError,"old_qq_queue"):run.build_plan(x)
        x=deepcopy(self.plan);q=x["frozen"]["cloud"]["qq"]["daily_cloud"];q["used_today"]=0;q["remaining"]=16
        with self.assertRaisesRegex(ValueError,"qq_today_counter_rollback"):run.build_plan(x)
        r=run.build_plan(self.plan);self.assertEqual(r["next_scope"],"cold_backup");self.assertEqual(r["commands"],[])
    def test_complete_cold_plan_only_to_draft_F2_classify_and_bulk_exclude(self):
        c=self.classify();self.assertGreaterEqual(c["eligible_user_count"],2)
        self.assertEqual(c["legacy_assistant_imported"],0);self.assertFalse(c["production_cutover_allowed"])
        self.assertNotIn(self.selected,json.dumps(c));self.assertNotIn("真实合成普通原话",json.dumps(c,ensure_ascii=False))
        before=self.hashes()
        self.approve("select_policy")
        dest=self.root/"selection.json"
        chosen=run.make_selection(self.cold_dirs["cloud"],self.cold_dirs["pc"],self.policy(c,exclude=(self.unselected,)),output=dest)
        self.plan["selection"]=chosen
        o=json.loads(dest.read_text());self.assertEqual(o["format"],SELECTION)
        self.assertIn(self.selected,o["readmitted_user_ops"]);self.assertNotIn(self.unselected,o["readmitted_user_ops"])
        self.assertNotIn(self.dep,o["readmitted_user_ops"])
        self.approve("convert_shadow")
        target=self.root/"s5";floor=self.root/"floor"
        report=convert(self.cold_dirs["cloud"],self.cold_dirs["pc"],Selection.read(dest),target=target,floor=floor)
        self.plan["conversion"]={"report":report,"manifest":json.loads((target/"inspection-manifest.json").read_text())}
        r=self.approve("prepare_isolated")
        self.assertEqual(r["status"],"draft_F2_only_real_F3_unimplemented")
        self.assertFalse(r["production_cutover_allowed"]);self.assertTrue((target/"INSPECTION_ONLY").exists())
        self.assertFalse(any(target.rglob("COMPONENT_DAILY_READY.json")));self.assertEqual(before,self.hashes())
        self.assertEqual(self.b.status()["used"],1)
        x=deepcopy(self.plan);x["reviews"].append({"scope":"activate_production","decision":uid(),"for_digest":"0"*64})
        with self.assertRaises(ValueError):run.build_plan(x)
    def test_selection_requires_fresh_proof_and_distinct_decision(self):
        c=self.classify();before=self.hashes();dest=self.root/"selection.json"
        for bad in (self.policy(c,exclude=(uid(),)),self.policy(c,"explicit",include=(self.dep,))):
            with self.assertRaises(ValueError):run.make_selection(self.cold_dirs["cloud"],self.cold_dirs["pc"],bad,output=dest)
        bad=self.policy(c);bad["decision"]=bad["approval"]
        with self.assertRaisesRegex(ValueError,"separate_selection_decision"):run.make_selection(self.cold_dirs["cloud"],self.cold_dirs["pc"],bad,output=dest)
        bad=self.policy(c);bad["proof_digest"]="a"*64
        with self.assertRaisesRegex(ValueError,"classification_changed"):run.make_selection(self.cold_dirs["cloud"],self.cold_dirs["pc"],bad,output=dest)
        self.assertFalse(dest.exists())
        s=run.make_selection(self.cold_dirs["cloud"],self.cold_dirs["pc"],self.policy(c,"none"),output=dest)
        self.assertEqual(s["selected_count"],0);self.assertEqual(self.hashes(),before)
    def test_cli_plan_does_not_execute_or_accept_unreviewed_commands(self):
        p=self.root/"plan.json";put(p,self.plan);before=self.hashes()
        r=subprocess.run([sys.executable,"-B","-X","utf8","-m","amadeus.web_component_migration_runbook","plan","--report",str(p),
                          "--acknowledge-dry-run"],capture_output=True,text=True,timeout=20)
        self.assertEqual(r.returncode,0,r.stdout+r.stderr)
        o=json.loads(r.stdout);self.assertEqual(o["commands"],[]);self.assertEqual(o["executed_commands"],0)
        self.assertEqual(self.hashes(),before);self.assertFalse(self.f.stopped)

    def test_exact_40_52_twelve_events_need_fresh_both_way_confirmation(self):
        self.f.pc.state("chat",{"op_id":uid(),"text":"second pc event"})
        for i in range(34):self.f.cloud.state("chat",{"op_id":uid(),"text":"older cloud fixture "+str(i)})
        self.f.settle()
        for i in range(12):self.f.cloud.state("chat",{"op_id":uid(),"text":"unsynced cloud fixture "+str(i)})
        self.plan={"format":run.FORMAT,"baseline":self.snap(5000),"reviews":[]}
        r=run.build_plan(self.plan);self.assertEqual((r["baseline"]["PC_events"],r["baseline"]["ECS_events"],r["baseline"]["unconfirmed_cloud"]),(40,52,12))
        self.approve("align_sync")
        self.plan["aligned"]=self.snap(6000)
        with self.assertRaisesRegex(ValueError,"watermarks_not_aligned_after_sync"):run.build_plan(self.plan)
        self.f.settle();self.plan["aligned"]=self.snap(7000)
        r=run.build_plan(self.plan);self.assertEqual(r["next_scope"],"freeze_old");self.assertEqual(r["commands"],[])
        self.assertEqual(self.plan["aligned"]["pc"]["pair"]["events"]["total"],52)
        self.assertFalse(self.f.stopped)
