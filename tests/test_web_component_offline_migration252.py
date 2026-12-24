"""Offline approved shadow engineering path on owned synthetic cold copies only."""
from contextlib import closing
from hashlib import sha256
from pathlib import Path
from shutil import copyfile
from tempfile import TemporaryDirectory
from unittest import TestCase
from uuid import uuid4
import json,os,sqlite3,subprocess,sys
from amadeus.web_component_offline_migration import Selection,inspect_shadows,convert,MARKER,FORMAT,SELECTION
from amadeus.web_memory_component_store import ComponentStore
from amadeus.web_replica import _digest_json
from amadeus.web_component_persistent_host import validate_existing,NodeSpec
from research.clients.web_amf2_migration145 import create_fixture

def uid():return str(uuid4())
def write(p,o):
    p.write_text(json.dumps(o,ensure_ascii=False),encoding="utf8")
    if os.name=="posix":p.chmod(0o600)

class Shadow252(TestCase):
    def setUp(self):
        self.root=Path(self.enterContext(TemporaryDirectory())).resolve()
        f=self.f=create_fixture(self.root/"owned");self.addCleanup(f.stop)
        self.agenda=uid();f.cloud.state("agenda",{"op_id":self.agenda,"title":"合成旧观测","date":"2030-01-01"})
        self.change=uid();f.cloud.state("agenda",{"op_id":self.change,"id":self.agenda,"title":"合成旧观测","date":"2030-01-03"})
        self.gone=uid();f.cloud.state("agenda",{"op_id":self.gone,"title":"待撤观测","date":"2030-02-01"})
        self.selected=uid();f.pc.state("chat",{"op_id":self.selected,"text":"显式选举的合成用户原话"})
        self.unselected=uid();f.cloud.state("chat",{"op_id":self.unselected,"text":"旧助手来源未知的普通原话"})
        self.dependent=uid();f.cloud.state("chat",{"op_id":self.dependent,"text":"合成旧观测在哪天？"})
        self.withdrawn=uid();f.cloud.state("chat",{"op_id":self.withdrawn,"text":"待撤观测在哪天？"})
        self.deleted=uid();f.cloud.state("delete",{"op_id":self.deleted,"id":self.gone})
        f.settle();f.stop();self.approval=uid()
        self.selection=Selection(self.approval,(self.selected,))
        self.shadows={}
        for n in ("cloud","pc"):
            d=self.root/("cold-"+n);d.mkdir(mode=0o700);self.shadows[n]=d
            for name in (n+".db",n+".db.sync.sqlite3"):
                copyfile(f.root/"legacy"/n/name,d/name)
                if os.name=="posix":(d/name).chmod(0o600)
            self.certify(n)
        self.target=self.root/"new-inspection";self.floor=self.root/"new-floor"
    def certify(self,n):
        d=self.shadows[n]
        write(d/MARKER,{"format":FORMAT,"purpose":"operator-approved-cold-backup","approval":self.approval,"node":n,
              "identity":self.f.expected[n],"stopped":True,"files":{"business":sha256((d/(n+".db")).read_bytes()).hexdigest(),
               "sync":sha256((d/(n+".db.sync.sqlite3")).read_bytes()).hexdigest()}})
    def inspect(self,choice=None):
        return inspect_shadows(self.shadows["cloud"],self.shadows["pc"],choice or self.selection)
    def convert(self,choice=None):
        return convert(self.shadows["cloud"],self.shadows["pc"],choice or self.selection,target=self.target,floor=self.floor)
    def snapshot(self):
        return {str(p):sha256(p.read_bytes()).hexdigest() for d in (*self.shadows.values(),self.f.root/"legacy"/"cloud",self.f.root/"legacy"/"pc")
                for p in d.iterdir() if p.is_file()}
    def open_new(self,n):
        manifest=json.loads((self.target/"inspection-manifest.json").read_text())
        return ComponentStore(self.target/n/"native.db",self.floor/n/"native.floor",node=n,pair=manifest["pair"])
    def test_explicit_copies_full_verify_no_unknown_assistant_preserve_history_and_tombstone(self):
        before=self.snapshot()
        report=self.inspect();self.assertEqual(before,self.snapshot());self.assertFalse(self.target.exists())
        self.assertEqual(report["current_agenda_count"],1);self.assertEqual(report["historical_agenda_version_count"],1)
        self.assertEqual(report["legacy_chat_blocked"],1);self.assertEqual(report["legacy_assistant_imported"],0)
        result=self.convert();self.assertEqual(result["re_admitted_user_count"],1)
        self.assertEqual(before,self.snapshot())
        self.assertTrue((self.target/"INSPECTION_ONLY").exists())
        self.assertFalse(any(self.target.rglob("COMPONENT_DAILY_READY.json")))
        public=json.dumps(result,ensure_ascii=False)
        for v in ("合成旧观测","显式选举的合成用户原话",self.agenda,self.f.expected["cloud"]):
            self.assertNotIn(v,public)
        for n in ("cloud","pc"):
            s=self.open_new(n);self.addCleanup(s.close)
            user,=s.references("user",mode="normal")[1]
            self.assertEqual(user.operation,self.selected);self.assertEqual(s.read(user,mode="normal"),"显式选举的合成用户原话")
            self.assertEqual(s.references("assistant",mode="normal")[1],())
            self.assertEqual(s.references("claim",mode="normal")[1],())
            _,v,_=s.agenda_versions(self.agenda,mode="normal")
            self.assertEqual([(json.loads(x.text)["date"],x.state) for x in v],[("2030-01-03","eligible"),("2030-01-01","retired")])
            self.assertEqual(s.agenda_versions(self.gone,mode="normal")[1],())
            with s._tx() as (db,_):self.assertTrue(db.execute("SELECT 1 FROM dead WHERE kind='agenda_subject' AND op=?",(self.gone,)).fetchone())
        with self.assertRaises(ValueError):self.convert()
    def test_no_marker_or_wrong_approval_refuses_and_no_in_place_path(self):
        wrong=Selection(uid(),())
        with self.assertRaisesRegex(ValueError,"cold_shadow_approval"):self.inspect(wrong)
        (self.shadows["pc"]/MARKER).unlink()
        with self.assertRaises(ValueError):self.convert()
        self.assertFalse(self.target.exists())
        self.certify("pc")
        with self.assertRaises(ValueError):convert(self.shadows["cloud"],self.shadows["pc"],self.selection,target=self.shadows["pc"],floor=self.floor)
        with self.assertRaises(ValueError):convert(self.shadows["cloud"],self.shadows["pc"],self.selection,target=self.shadows["pc"]/"nested",floor=self.floor)
    def test_legacy_selection_dependent_or_withdrawn_refused(self):
        for o in (self.dependent,self.withdrawn,uid()):
            with self.assertRaisesRegex(ValueError,"legacy_user_re_admission_refused"):self.convert(Selection(self.approval,(o,)))
            self.assertFalse(self.target.exists())
        empty=self.convert(Selection(self.approval,()))
        self.assertEqual(empty["re_admitted_user_count"],0)
        s=self.open_new("pc");self.addCleanup(s.close);self.assertEqual(s.references("user",mode="normal")[1],())
    def test_modified_hash_or_same_watermark_different_events_refused(self):
        d=self.shadows["pc"]/"pc.db"
        with closing(sqlite3.connect(d)) as db,db:
            r=db.execute("SELECT node,seq,body FROM events WHERE action='agenda' AND body IS NOT NULL LIMIT 1").fetchone()
            b=json.loads(r[2]);b["title"]="伪造"
            db.execute("UPDATE events SET body=?,body_hash=? WHERE node=? AND seq=?",(json.dumps(b),_digest_json(b),r[0],r[1]))
        with self.assertRaisesRegex(ValueError,"shadow_changed"):self.convert()
        self.certify("pc")
        with self.assertRaisesRegex(ValueError,"same_watermark_different_shadow_events"):self.convert()
        self.assertFalse(self.target.exists())
    def test_private_unknown_schema_quarantine_and_nonquiescent_refuse(self):
        d=self.shadows["pc"]/"pc.db"
        with closing(sqlite3.connect(d)) as db,db:
            db.execute("CREATE TABLE private_shadow_fixture(text TEXT)");db.execute("INSERT INTO private_shadow_fixture VALUES('不可迁入私密')")
        self.certify("pc")
        with self.assertRaisesRegex(ValueError,"unknown_shadow_schema"):self.convert()
        with closing(sqlite3.connect(d)) as db,db:
            db.execute("DROP TABLE private_shadow_fixture");db.execute("UPDATE events SET held=1 WHERE seq=1")
        self.certify("pc")
        with self.assertRaisesRegex(ValueError,"metadata_not_settled"):self.convert()
        with closing(sqlite3.connect(d)) as db,db:db.execute("UPDATE events SET held=0")
        self.certify("pc")
        (d.parent/(d.name+"-wal")).write_bytes(b"synthetic-wal")
        with self.assertRaisesRegex(ValueError,"nonquiescent_shadow"):self.convert()
        self.assertFalse(self.target.exists())
    def test_explicit_cli_report_only_then_convert_no_paths_or_identifiers(self):
        approval_file=self.root/"approval.json";write(approval_file,{"format":SELECTION,"approval":self.approval,"readmitted_user_ops":[self.selected]})
        base=[sys.executable,"-B","-X","utf8","-m","amadeus.web_component_offline_migration","--cloud-shadow",str(self.shadows["cloud"]),
              "--pc-shadow",str(self.shadows["pc"]),"--approval-file",str(approval_file),"--acknowledge-inspection-only"]
        process=subprocess.run([*base,"--inspect-only"],capture_output=True,text=True,timeout=25)
        self.assertEqual(process.returncode,0,process.stdout);o=json.loads(process.stdout)
        self.assertFalse(o["production_cutover_allowed"]);self.assertNotIn(self.selected,process.stdout)
        process=subprocess.run([*base,"--target",str(self.target),"--floor",str(self.floor)],capture_output=True,text=True,timeout=25)
        self.assertEqual(process.returncode,0,process.stdout);self.assertTrue(json.loads(process.stdout)["candidate_created"])
        self.assertTrue((self.target/"inspection-manifest.json").is_file())
        self.assertNotIn(self.approval,process.stdout)
    def test_oversize_or_overlimit_old_metadata_fail_closed(self):
        d=self.shadows["pc"]/"pc.db"
        with open(d,"ab") as f:f.truncate(64*1024*1024+1)
        # Manifest can be supplied but old size cap rejects before reading it.
        self.certify("pc")
        with self.assertRaisesRegex(ValueError,"shadow_size_limit"):self.convert()
        self.assertFalse(self.target.exists())
    def test_tombstone_synthetic_old_redaction_without_explicit_delete_is_preserved(self):
        # Simulate already-redacted cold snapshots where the final original
        # delete frame is not retained, but durable deletion proofs remain.
        for role,d in self.shadows.items():
            with closing(sqlite3.connect(d/(role+".db"))) as db,db:
                node,seq=db.execute("SELECT node,seq FROM events WHERE op_id=?",(self.deleted,)).fetchone()
                self.assertEqual(node,"cloud")
                self.assertEqual(seq,db.execute("SELECT max(seq) FROM events WHERE node='cloud'").fetchone()[0])
                db.execute("DELETE FROM events WHERE op_id=?",(self.deleted,))
                db.execute("DELETE FROM operations WHERE op_id=?",(self.deleted,))
                db.execute("UPDATE replica SET "+("head" if role=="cloud" else "received")+"=? WHERE one=1",(seq-1,))
            with closing(sqlite3.connect(d/(role+".db.sync.sqlite3"))) as db,db:
                column="head_floor=?,confirmed=?" if role=="cloud" else "in_floor=?,remote_head=?"
                db.execute("UPDATE sync_receipt SET "+column+" WHERE singleton=1",(seq-1,seq-1))
            self.certify(role)
        report=self.convert();self.assertEqual(report["synthesized_tombstones"],1)
        for n in ("cloud","pc"):
            s=self.open_new(n);self.addCleanup(s.close)
            with s._tx() as (db,_):self.assertTrue(db.execute("SELECT 1 FROM dead WHERE kind='agenda_subject' AND op=?",(self.gone,)).fetchone())
            self.assertEqual(s.agenda_versions(self.gone,mode="normal")[1],())
