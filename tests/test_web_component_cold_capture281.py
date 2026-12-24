"""Temporary AMF1 sources only. No live service, account, or external calls."""
from contextlib import closing
from copy import deepcopy
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
from uuid import uuid4
from unittest import TestCase
from tempfile import TemporaryDirectory

from amadeus import web_component_cold_capture as cap
from amadeus import web_component_migration_runbook as book
from amadeus import web_component_offline_migration as old
from amadeus.qq_channel import QQInbox
from amadeus.qq_core import QQConversation
from amadeus.qq_proactive import QQProactiveOutbox,Policy
from amadeus.qq_cloud_budget import DailyQQCloudBudget
from research.clients.web_amf2_migration145 import create_fixture


def uid():return str(uuid4())
def sha(p):return sha256(p.read_bytes()).hexdigest()


class Capture281(TestCase):
    def setUp(self):
        self.root=Path(self.enterContext(TemporaryDirectory())).resolve()
        self.f=create_fixture(self.root/"legacy-fixture")
        self.addCleanup(self.f.stop)
        self.q=self.root/"existing-qq";self.q.mkdir(mode=0o700)
        self.ex={r:self.root/(r+"-exchange") for r in cap.OTHER}
        self.dst={r:self.root/(r+"-cold") for r in cap.OTHER}
        self.src={r:self.f.root/"legacy"/r for r in cap.OTHER}
        for path in self.ex.values():path.mkdir(mode=0o700)
        owner="fixture-owner"
        QQInbox.initialize(self.q/cap.QQ["inbox"],owner)
        QQConversation.initialize(self.q/cap.QQ["dialogue"],owner_id=owner)
        QQProactiveOutbox(self.q/cap.QQ["proactive"],owner,policy=Policy(daily_cap=16,quiet_start=None,quiet_end=None,cooldown_seconds=0))
        DailyQQCloudBudget.initialize(self.q/cap.QQ["daily_cloud"],owner,"qwen-flash","llm-capture281",16)
        self.b=DailyQQCloudBudget(self.q/cap.QQ["daily_cloud"],owner)
        self.b.debit("old:1","qwen-flash","llm-capture281.cn-beijing.maas.aliyuncs.com","/compatible-mode/v1/chat/completions")
        self.agenda=uid()
        self.f.pc.state("chat",{"op_id":uid(),"text":"SYNTHETIC PC test only"})
        self.f.cloud.state("chat",{"op_id":uid(),"text":"SYNTHETIC cloud test only"})
        self.f.cloud.state("agenda",{"op_id":self.agenda,"date":"2032-02-11","title":"SYNTH agenda"})
        self.f.settle();self.f.stop()
        for r in cap.OTHER:
            for p in cap._paths(self.src[r],r,self.q if r=="cloud" else None).values():
                if os.name=="posix":p.chmod(0o600)
        self.a=uid();self.freeze=uid();self.procs={}

    def cmd(self,r):
        return [sys.executable,"-B","-X","utf8","-m","amadeus.web_component_cold_capture","hold",
                "--role",r,"--state",str(self.src[r]),"--cold",str(self.dst[r]),"--exchange",str(self.ex[r]),
                "--freeze-decision",self.freeze,"--cold-approval",self.a,"--ack-existing-writers-stopped",
                "--ack-private-paths-and-approved-copy"]+(["--qq-state",str(self.q)] if r=="cloud" else [])
    def start(self,r):
        p=subprocess.Popen(self.cmd(r),stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,
                           encoding="utf8",creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
        def stop():
            p.stdin.close()
            try:p.wait(timeout=8)
            except subprocess.TimeoutExpired:p.kill();p.wait(timeout=5)
            p.stdout.close();p.stderr.close()
        self.addCleanup(stop);self.procs[r]=p
        return self.read(r)
    def read(self,r):
        line=self.procs[r].stdout.readline()
        if not line:
            self.fail("no receipt: "+self.procs[r].stderr.read()[:500])
        return json.loads(line)
    def step(self,r,op):
        p=self.procs[r];p.stdin.write(op+"\n");p.stdin.flush()
        return self.read(r)
    def transfer(self,phase):
        for r,peer in cap.OTHER.items():
            n=r+"."+phase+".json";shutil.copy2(self.ex[r]/n,self.ex[peer]/n)
    def check_locks(self):
        for r in cap.OTHER:
            for path in cap._paths(self.src[r],r,self.q if r=="cloud" else None).values():
                with closing(sqlite3.connect(path,timeout=0,isolation_level=None)) as db:
                    with self.assertRaisesRegex(sqlite3.OperationalError,"locked"):db.execute("BEGIN IMMEDIATE")
    def full(self):
        for r in cap.OTHER:self.assertEqual(self.start(r).get("status"),"waiting_for_peer_ready_then_capture")
        self.check_locks();self.transfer("ready")
        for r in cap.OTHER:self.assertEqual(self.step(r,"capture").get("status"),"waiting_for_peer_prepared_then_seal")
        self.check_locks();self.transfer("prepared")
        for r in cap.OTHER:self.assertEqual(self.step(r,"seal").get("status"),"sealed_keep_all_old_services_stopped")
    def test_actual_two_capture_processes_and_shadow_conversion(self):
        src={k:sha(v) for r in cap.OTHER for k,v in cap._paths(self.src[r],r,self.q if r=="cloud" else None).items()}
        self.full()
        receipt=cap.verify_pair(self.dst["cloud"],self.dst["pc"],expected_approval=self.a)
        self.assertFalse(receipt["production_cutover_allowed"]);self.assertEqual(receipt["files_sha256"],src)
        for r in cap.OTHER:
            for k,path in cap._paths(self.src[r],r,self.q if r=="cloud" else None).items():self.assertEqual(sha(path),src[k])
        cl=book.classification(self.dst["cloud"],self.dst["pc"],self.a)
        self.assertEqual(cl["eligible_user_count"],2)
        selection=self.root/"approved-selection.json"
        policy=dict(format=book.POLICY,approval=self.a,decision=uid(),proof_digest=cl["proof_digest"],
                    strategy="all_eligible",included_user_ops=[],excluded_user_ops=[])
        result=book.make_selection(self.dst["cloud"],self.dst["pc"],policy,output=selection)
        self.assertEqual(result["selected_count"],2)
        target=self.root/"inspection";floor=self.root/"floor"
        converted=old.convert(self.dst["cloud"],self.dst["pc"],old.Selection.read(selection),target=target,floor=floor)
        self.assertTrue(converted["candidate_created"]);self.assertTrue((target/"INSPECTION_ONLY").is_file())
        self.assertEqual(cl["legacy_assistant_imported"],0)
        self.assertEqual(self.b.status()["used"],1)
        v=subprocess.run([sys.executable,"-B","-m","amadeus.web_component_cold_capture","verify",
            "--cloud-shadow",str(self.dst["cloud"]),"--pc-shadow",str(self.dst["pc"]),"--cold-approval",self.a,
            "--ack-verify-cold-copies"],capture_output=True,text=True,timeout=30)
        self.assertEqual(v.returncode,0,v.stdout);self.assertNotIn(self.a,v.stdout)
        p=self.dst["cloud"]/"qq"/cap.QQ["daily_cloud"]
        with p.open("ab") as f:f.write(b"changed")
        with self.assertRaisesRegex(ValueError,"sealed_copy_changed"):cap.verify_pair(self.dst["cloud"],self.dst["pc"],expected_approval=self.a)

    def test_busy_qq_denied_and_all_previous_reservations_released(self):
        with closing(sqlite3.connect(self.q/cap.QQ["daily_cloud"],timeout=0)) as db:
            db.execute("BEGIN IMMEDIATE")
            self.assertEqual(self.start("cloud").get("error"),"old_writer_busy_or_lock_failed")
        self.assertFalse(self.dst["cloud"].exists())
        self.assertFalse(any(self.ex["cloud"].iterdir()))
        for p in cap._paths(self.src["cloud"],"cloud",self.q).values():
            with closing(sqlite3.connect(p,timeout=0)) as db:db.execute("BEGIN IMMEDIATE")

    def test_missing_wrong_peer_does_not_publish_marker(self):
        self.assertIn("status",self.start("pc"));local=json.loads((self.ex["pc"]/"pc.ready.json").read_text())
        wrong=deepcopy(local);wrong.update(role="cloud",nonce=uid(),identity=uid(),peer=local["identity"])
        old._write_new(self.ex["pc"]/"cloud.ready.json",wrong)
        self.assertEqual(self.step("pc","capture").get("error"),"pair_capture_mismatch")
        self.assertFalse(self.dst["pc"].exists())

    def test_aborted_half_cannot_be_presented_as_sealed_shadow(self):
        for r in cap.OTHER:self.assertIn("status",self.start(r))
        self.transfer("ready")
        self.assertIn("status",self.step("pc","capture"))
        self.assertFalse((self.dst["pc"]/old.MARKER).exists())
        self.assertEqual(self.step("pc","abort").get("error"),"wrong_step_or_capture_aborted")
        self.assertFalse((self.dst["pc"]/cap.RECEIPT).exists())

    def test_no_existing_output_or_nested_destination_overwritten(self):
        self.dst["pc"].mkdir(mode=0o700)
        self.assertEqual(self.start("pc").get("error"),"new_output_required")
        self.dst["cloud"]=self.src["cloud"]/"bad-destination"
        self.assertEqual(self.start("cloud").get("error"),"separate_capture_roots_required")

    def test_old_prepared_from_another_attempt_rejected_before_seal(self):
        for r in cap.OTHER:self.assertIn("status",self.start(r))
        self.transfer("ready")
        for r in cap.OTHER:self.assertIn("status",self.step(r,"capture"))
        n="cloud.prepared.json";o=json.loads((self.ex["cloud"]/n).read_text())
        o["sessions"]["pc"]["nonce"]=uid();old._write_new(self.ex["pc"]/n,o)
        self.assertEqual(self.step("pc","seal").get("error"),"stale_peer_capture")
        self.assertFalse((self.dst["pc"]/old.MARKER).exists())

    def test_parent_crash_releases_kernel_locks_and_never_seals(self):
        from time import monotonic,sleep
        self.assertIn("status",self.start("pc"))
        self.procs["pc"].kill();self.procs["pc"].wait(timeout=5)
        path=self.src["pc"]/"pc.db";end=monotonic()+5
        with closing(sqlite3.connect(path,timeout=0,isolation_level=None)) as db:
            while True:
                try:db.execute("BEGIN IMMEDIATE");break
                except sqlite3.OperationalError:
                    if monotonic()>=end:raise
                    sleep(.03)
        self.assertFalse(self.dst["pc"].exists())
