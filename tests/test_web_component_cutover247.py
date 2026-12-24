"""Two independent node processes on owned #145/#221 synthetic data. No real path/SSH."""
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4
from shutil import copyfile
import json,os,secrets,subprocess,sys
from unittest import TestCase
from amadeus.web_component_cutover import CutoverSpec,CutoverCoordinator,selected_digest
from amadeus.web_memory_component_store import ComponentStore
from amadeus.web_component_external_witness import ComponentExternalWitness
from amadeus.web_memory_preflight import TZ
from amadeus.qq_channel import QQInbox
from amadeus.qq_core import QQConversation
from amadeus.qq_transport import QQInbound
from amadeus.qq_proactive import QQProactiveOutbox,Policy,Candidate
from amadeus.qq_cloud_budget import DailyQQCloudBudget
from research.clients.web_amf2_migration145 import create_fixture
from research.clients.web_memory_component_migration221 import plan_fixture,assert_current,build_fixture_candidate

def uid():return str(uuid4())
def safe_copy(a,b):
    copyfile(a,b)
    if os.name=="posix":b.chmod(0o600)

class Cutover247(TestCase):
    def setUp(self):
        self.temp=Path(self.enterContext(TemporaryDirectory())).resolve()
        f=self.f=create_fixture(self.temp/"owned");self.addCleanup(f.stop)
        aid=uid();f.cloud.state("agenda",{"op_id":aid,"title":"合成旧日程","date":"2030-01-01"})
        selected=uid();f.pc.state("chat",{"op_id":selected,"text":"明确合成旧用户原话"})
        self.unselected=uid();f.cloud.state("chat",{"op_id":self.unselected,"text":"未选旧用户保留核查"})
        f.settle();f.stop()
        self.plan=plan_fixture(f)
        c=build_fixture_candidate(f,self.plan,allow_legacy_user_ops=(selected,))
        self.assertEqual(c.report["legacy_assistant_imported"],0);self.assertEqual(c.report["re_admitted_user_count"],1)
        pair=c.pair;c.close()
        self.root=f.root;(self.root/"SYNTHETIC247").write_text("isolated coordinator test")
        for name in ("activation-sim","activation-floors","coord","coord-floor","external247","qq-frozen"):
            (self.root/name).mkdir(mode=0o700)
        (self.root/"activation-sim"/"INSPECTION_ONLY").write_text("never serve production")
        for role in ("pc","cloud"):
            (self.root/"activation-sim"/role).mkdir(mode=0o700)
            (self.root/"activation-floors"/role).mkdir(mode=0o700)
            safe_copy(self.root/"component221"/(role+".sqlite3"),self.root/"activation-sim"/role/"native.db")
            safe_copy(self.root/"component221-witness"/(role+".sqlite3"),self.root/"activation-floors"/role/"floor.db")
        self.spec=CutoverSpec(pair,uid(),uid(),self.plan.lineage,selected_digest([selected]),1)
        a=self.openstore("cloud");b=self.openstore("pc")
        try:ComponentExternalWitness.initialize(self.root/"external247"/"component.db",(a,b))
        finally:a.close();b.close()
        self.path=self.root/"coord"/"state.db";self.floor=self.root/"coord-floor"/"state.db"
        self.keys={r:secrets.token_bytes(32) for r in ("cloud","pc")}
        self.coord=CutoverCoordinator.initialize(self.path,self.floor,self.spec,keys=self.keys)
        self.day=datetime(2030,1,1,12,tzinfo=TZ);self.clock=lambda:self.day.timestamp()
        q=self.root/"qq-frozen";self.owner="fixture-owner"
        file=q/"qq_inbox.sqlite3";QQInbox.initialize(file,self.owner);self.inbox=QQInbox(file,self.owner,clock=self.clock)
        self.inbox.put(QQInbound("old-claimed",self.owner,"合成未知发送",self.day.isoformat()));self.inbox.claim()
        self.inbox.put(QQInbound("old-pending",self.owner,"合成待隔离原话",self.day.isoformat()))
        self.receipt=q/"qq_dialogue.sqlite3";QQConversation.initialize(self.receipt,owner_id=self.owner)
        rec=QQConversation(None,self.receipt,owner_id=self.owner)
        rec._reserve(uid()) # unresolved source receipt is retained
        self.out=QQProactiveOutbox(q/"qq_proactive.sqlite3",self.owner,clock=self.clock,policy=Policy(quiet_start=None,quiet_end=None,daily_cap=16,cooldown_seconds=0))
        self.out.set_enabled(self.owner,True)
        x=Candidate("agenda","old-intent","old-rev",int(self.clock()+1000),"合成已尝试")
        self.out.offer(self.owner,x)
        self.assertEqual(self.out.dispatch(self.owner,resolve=lambda k,i:x,permitted=lambda o:True,send=lambda *args:""),"uncertain")
        self.bpath=q/"qq_cloud_daily.sqlite3"
        DailyQQCloudBudget.initialize(self.bpath,self.owner,"qwen-flash","llm-legacy247",16)
        self.budget=DailyQQCloudBudget(self.bpath,self.owner,self.clock)
        for i in range(15):self.budget.debit("old:"+str(i),"qwen-flash","llm-legacy247.cn-beijing.maas.aliyuncs.com","/compatible-mode/v1/chat/completions")
    def openstore(self,role):
        return ComponentStore(self.root/"activation-sim"/role/"native.db",self.root/"activation-floors"/role/"floor.db",pair=self.spec.pair,node=role)
    def worker(self,role,action,**extra):
        from dataclasses import asdict
        inp={"root":str(self.root),"spec":asdict(self.spec),"role":role,"action":action,
             "sample":self.day.isoformat(),"key":self.keys[role].hex(),**extra}
        if action in ("start","write","write_crash"):inp["keys"]={k:v.hex() for k,v in self.keys.items()}
        child=subprocess.run([sys.executable,"-B","-X","utf8","-m","research.clients.web_component_cutover247"],capture_output=True,text=True,input=json.dumps(inp),timeout=25)
        data=json.loads(child.stdout) if child.stdout else {}
        return child.returncode,data
    def probe(self,role,step,**extra):
        self.assertTrue(assert_current(self.f,self.plan))
        code,p=self.worker(role,"probe",step=step,**extra);self.assertEqual(code,0,p)
        return self.coord.observe(p)
    def stages(self):
        for step in ("F0","F1","F2"):
            for role in ("cloud","pc"):self.probe(role,step)
    def commit(self):
        self.stages();challenge=self.coord.prepare_commit(approval=self.spec.approval)
        self.probe("cloud","F3_CHECK",challenge=challenge)
        with self.assertRaisesRegex(ValueError,"not_ready"):self.coord.commit(approval=self.spec.approval)
        # Coordinator genuinely closed/reopened; persistent challenge and one vote retained.
        self.coord=CutoverCoordinator(self.path,self.floor,keys=self.keys)
        self.assertEqual(self.coord.prepare_commit(approval=self.spec.approval),challenge)
        self.probe("pc","F3_CHECK",challenge=challenge)
        return self.coord.commit(approval=self.spec.approval)

    def test_two_processes_stages_commit_write_restart_old_qq_state_preserved(self):
        # File fingerprints from exact closed old QQ state, not just counts.
        old={p.name:p.read_bytes() for p in (self.root/"qq-frozen").iterdir() if p.is_file()}
        tokens=self.commit()
        # Lost COMMIT response after durable coordinator transaction: exact same
        # tokens, not a second epoch or any authorization to restore old.
        self.coord=CutoverCoordinator(self.path,self.floor,keys=self.keys)
        self.assertEqual(tokens,self.coord.commit(approval=self.spec.approval))
        self.assertTrue(self.coord.status()["committed"]);self.assertFalse(self.coord.status()["qq_resume_allowed"])
        for role in ("cloud","pc"):
            code,out=self.worker(role,"start",token=tokens[role]);self.assertEqual(code,0,out)
        code,out=self.worker("cloud","write",token=tokens["cloud"]);self.assertEqual(code,0,out)
        new=out["new_op"]
        code,reopened=self.worker("cloud","start",token=tokens["cloud"]);self.assertEqual(code,0,reopened)
        s=self.openstore("cloud")
        try:self.assertEqual(len([r for r in s.references("assistant",mode="normal")[1] if r.operation==new]),1)
        finally:s.close()
        self.assertTrue((self.root/"component221"/"INSPECTION_ONLY").exists())
        self.assertTrue((self.root/"activation-sim"/"INSPECTION_ONLY").exists())
        self.assertTrue(assert_current(self.f,self.plan))
        self.assertEqual({p.name:p.read_bytes() for p in (self.root/"qq-frozen").iterdir() if p.is_file()},old)
        self.assertEqual(self.budget.status()["used"],15)
        self.assertEqual(self.inbox.counts(),{"claimed":1,"pending":1})
        self.assertEqual(self.out.status(self.owner)["counts"],{"uncertain":1})
        self.assertFalse(self.coord.status()["old_start_allowed"])

    def test_one_node_failed_before_ready_and_explicit_abort_stays_closed(self):
        self.probe("cloud","F0")
        with self.assertRaisesRegex(ValueError,"not_ready"):self.coord.commit(approval=self.spec.approval)
        self.probe("pc","F0");self.probe("cloud","F1")
        self.coord.abort(approval=self.spec.approval,reason="node_failed")
        with self.assertRaisesRegex(ValueError,"blocked"):self.probe("pc","F1")
        state=self.coord.status()
        self.assertEqual(state["phase"],"ABORT");self.assertFalse(state["old_start_allowed"])
        self.assertFalse(state["committed"])
        code,out=self.worker("cloud","start",token={});self.assertNotEqual(code,0)

    def test_old_qq_ledger_changes_in_f2_reprobe_latch_abort(self):
        self.stages()
        challenge=self.coord.prepare_commit(approval=self.spec.approval)
        # Synthetic previously blocked old sidecar action occurred after readiness.
        self.budget.debit("unexpected-16th","qwen-flash","llm-legacy247.cn-beijing.maas.aliyuncs.com","/compatible-mode/v1/chat/completions")
        with self.assertRaisesRegex(ValueError,"frozen_state_changed"):self.probe("cloud","F3_CHECK",challenge=challenge)
        self.assertTrue(self.coord.status()["blocked"])
        self.assertEqual(self.budget.status()["used"],16)
        with self.assertRaisesRegex(ValueError,"not_ready"):self.coord.commit(approval=self.spec.approval)

    def test_target_drift_after_commit_before_start_blocks_forward_old_never(self):
        tokens=self.commit()
        s=self.openstore("pc")
        try:s.append_turn(uid(),"synthetic premature change","はい。｜合成。",context=s.freeze([],mode="normal"),mode="normal")
        finally:s.close()
        code,out=self.worker("pc","start",token=tokens["pc"]);self.assertNotEqual(code,0,out)
        self.assertEqual(out["error"],"cutover_forward_repair_required")
        self.assertTrue(self.coord.status()["committed"]);self.assertTrue(self.coord.status()["blocked"])
        self.assertFalse(self.coord.status()["old_start_allowed"])
        code,out=self.worker("cloud","start",token=tokens["cloud"]);self.assertNotEqual(code,0,out)

    def test_coordinator_restore_old_copy_and_forged_probe_denied(self):
        stale=self.root/"stale-coordinator";safe_copy(self.path,stale)
        code,p=self.worker("cloud","probe",step="F0");self.assertEqual(code,0)
        forged=json.loads(json.dumps(p));forged["payload"]["old"]["head"]+=1
        with self.assertRaisesRegex(ValueError,"bad_attestation"):self.coord.observe(forged)
        self.coord.observe(p);self.probe("pc","F0")
        safe_copy(stale,self.path)
        with self.assertRaisesRegex(ValueError,"witness_mismatch"):CutoverCoordinator(self.path,self.floor,keys=self.keys)

    def test_real_child_crash_after_witness_write_and_two_file_rollback_denied(self):
        tokens=self.commit()
        native=self.root/"activation-sim"/"cloud"/"native.db"
        floor=self.root/"activation-floors"/"cloud"/"floor.db"
        old_data=self.temp/"before-write.db";old_floor=self.temp/"before-write.floor"
        safe_copy(native,old_data);safe_copy(floor,old_floor)
        code,_=self.worker("cloud","write_crash",token=tokens["cloud"])
        self.assertEqual(code,77)
        # Coordinator has first admission but no after-write progress. Only
        # independent component witness knows that it really advanced.
        safe_copy(old_data,native);safe_copy(old_floor,floor)
        code,out=self.worker("cloud","start",token=tokens["cloud"])
        self.assertNotEqual(code,0);self.assertEqual(out["error"],"cutover_forward_repair_required")
        self.assertTrue(self.coord.status()["committed"]);self.assertFalse(self.coord.status()["old_start_allowed"])

    def test_expired_commit_challenge_requires_both_new_probes(self):
        self.stages()
        old=self.coord.prepare_commit(approval=self.spec.approval)
        self.probe("cloud","F3_CHECK",challenge=old)
        self.probe("pc","F3_CHECK",challenge=old)
        import time
        now=time.time()+200
        coordinator=CutoverCoordinator(self.path,self.floor,keys=self.keys,clock=lambda:now)
        with self.assertRaisesRegex(ValueError,"challenge_expired"):coordinator.commit(approval=self.spec.approval)
        renewed=coordinator.prepare_commit(approval=self.spec.approval)
        self.assertNotEqual(renewed,old)
        self.assertEqual(coordinator.status()["commit_confirmed_nodes"],())
        with self.assertRaisesRegex(ValueError,"not_ready"):coordinator.commit(approval=self.spec.approval)
