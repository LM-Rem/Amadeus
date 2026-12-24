from contextlib import closing
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from uuid import uuid4
import json
import sqlite3

from research.clients.web_amf2_migration145 import create_fixture
from research.clients.web_memory_component_migration221 import plan_fixture,assert_current,build_fixture_candidate
from amadeus import web_replica


class MigrationPlan(TestCase):
    def setUp(self):
        self.root=Path(self.enterContext(TemporaryDirectory())).resolve()
        self.f=create_fixture(self.root/"fixture");self.addCleanup(self.f.stop)
    def add_agenda(self,title="synthetic agenda",date="2030-02-01"):
        op=str(uuid4())
        self.f.cloud.state("agenda",{"op_id":op,"title":title,"date":date})
        return op
    def fingerprint(self):
        return {p.relative_to(self.root):sha256(p.read_bytes()).hexdigest() for p in self.root.rglob("*") if p.is_file()}
    def test_migration_plan_keeps_history_separate_and_does_not_write(self):
        secret="synthetic-secret-old-raw-text"
        old=self.add_agenda(secret)
        # Explicit real revision, and independent ordinary message from PC side.
        self.f.cloud.state("agenda",{"op_id":str(uuid4()),"id":old,"title":secret,"date":"2030-03-01"})
        gone=self.add_agenda("to delete")
        self.f.cloud.state("chat",{"op_id":str(uuid4()),"text":"to delete在哪天？"})
        self.f.cloud.state("delete",{"op_id":str(uuid4()),"id":gone})
        self.f.pc.state("chat",{"op_id":str(uuid4()),"text":secret})
        self.f.settle();self.f.stop()
        before=self.fingerprint()
        plan=plan_fixture(self.f)
        public=plan.public()
        count=public["counts"]
        self.assertEqual(count["current_agenda_candidate"],1)
        self.assertEqual(count["historical_agenda_version"],1)
        self.assertEqual(count["retired_agenda_version"],1)
        self.assertEqual(count["withdrawal_control"],1)
        self.assertEqual(count["legacy_inspection_only"],1)
        self.assertEqual(count["legacy_blocked"],1)
        self.assertFalse(public["production_cutover_allowed"])
        self.assertEqual(public["active_legacy_chat_count"],0)
        self.assertNotIn(secret,json.dumps(public))
        self.assertNotIn(old,json.dumps(public))
        self.assertTrue(assert_current(self.f,plan))
        self.assertEqual(self.fingerprint(),before)
    def test_must_own_and_stop_both_sources(self):
        with self.assertRaisesRegex(ValueError,"owned_stopped"):
            plan_fixture(self.f)
        self.f.stop()
        with self.assertRaisesRegex(ValueError,"owned_stopped"):
            plan_fixture(self.f.root)
    def test_equal_watermark_different_source_refused(self):
        self.add_agenda();self.f.settle();self.f.stop()
        plan_fixture(self.f)
        p=self.f.pc.store.path
        with closing(sqlite3.connect(p)) as db,db:
            row=db.execute("SELECT node,seq,body FROM events WHERE action='agenda'").fetchone()
            body=json.loads(row[2]);body["title"]="changed"
            db.execute("UPDATE events SET body=?,body_hash=? WHERE node=? AND seq=?",
                       (json.dumps(body),web_replica._digest_json(body),row[0],row[1]))
        with self.assertRaises(ValueError):plan_fixture(self.f)

    def test_new_component_conversion_isolated_legacy_user_only_optin(self):
        aid=self.add_agenda("前序模型","2030-02-01")
        revised=str(uuid4())
        self.f.cloud.state("agenda",{"op_id":revised,"id":aid,"title":"前序模型","date":"2030-03-01"})
        oid=str(uuid4())
        self.f.pc.state("chat",{"op_id":oid,"text":"独立合成用户原话。"})
        untouched=str(uuid4())
        self.f.cloud.state("chat",{"op_id":untouched,"text":"旧未知答复保留核对。"})
        self.f.settle();self.f.stop()
        p=plan_fixture(self.f)
        source={k:v for k,v in self.fingerprint().items() if "legacy" in k.parts}
        new=build_fixture_candidate(self.f,p,allow_legacy_user_ops=(oid,))
        self.addCleanup(new.close)
        self.assertEqual(new.report["legacy_assistant_imported"],0)
        self.assertEqual(new.report["re_admitted_user_count"],1)
        self.assertNotIn(untouched,new.user_refs)
        old,current=new.agendas["cloud",aid],new.agendas["cloud",revised]
        for store in (new.cloud,new.pc):
            self.assertEqual(store.read(new.user_refs[oid],mode="normal"),"独立合成用户原话。")
            self.assertEqual(json.loads(store.read(current,mode="normal"))["date"],"2030-03-01")
            self.assertEqual(store.status(old,mode="normal"),"retired")
            self.assertEqual(json.loads(store.inspect_agenda_version(old,mode="normal").text)["date"],"2030-02-01")
            self.assertLessEqual(store.describe(new.user_refs[oid],mode="normal").recorded_ms,store.describe(new.user_refs[oid],mode="normal").written_ms)
            rev,refs,more=store.references("assistant",mode="normal")
            self.assertEqual(refs,())
        replay=new.pc.export(0,mode="normal")
        new.cloud.withdraw(str(uuid4()),"turn",oid,mode="normal")
        cursor=new.pc.stats(mode="normal")["received"]
        batch=new.cloud.export(cursor,mode="normal")
        new.pc.ingest(batch,authenticated_peer="cloud",mode="normal")
        new.cloud.ingest(replay,authenticated_peer="pc",mode="normal")
        for store in (new.cloud,new.pc):
            store.rebuild(mode="normal")
            self.assertNotEqual(store.status(new.user_refs[oid],mode="normal"),"eligible")
            self.assertEqual(json.loads(store.read(current,mode="normal"))["date"],"2030-03-01")
        self.assertEqual({k:v for k,v in self.fingerprint().items() if "legacy" in k.parts},source)
        with self.assertRaisesRegex(ValueError,"new_component_candidate_required"):
            build_fixture_candidate(self.f,p)
    def test_prohibit_legacy_dependent_user(self):
        aid=self.add_agenda("依赖合成");op=str(uuid4())
        self.f.cloud.state("chat",{"op_id":op,"text":"依赖合成在哪天？"})
        self.f.settle();self.f.stop()
        p=plan_fixture(self.f)
        with self.assertRaisesRegex(ValueError,"re_admission_refused"):
            build_fixture_candidate(self.f,p,allow_legacy_user_ops=(op,))
        self.assertFalse((self.f.root/"component221").exists())
    def test_default_old_user_not_re_admitted_and_deleted_agenda_stays_dead(self):
        aid=self.add_agenda("gone legacy agenda")
        self.f.cloud.state("delete",{"op_id":str(uuid4()),"id":aid})
        q=str(uuid4());self.f.pc.state("chat",{"op_id":q,"text":"普通旧记录"});self.f.settle();self.f.stop()
        new=build_fixture_candidate(self.f,plan_fixture(self.f));self.addCleanup(new.close)
        self.assertFalse(new.user_refs)
        self.assertFalse(new.agendas)
        self.assertEqual(new.report["active_legacy_chat_count"],0)
        for s in (new.cloud,new.pc):
            rev,refs,more=s.references("user",mode="normal");self.assertEqual(refs,())
            with self.assertRaises(ValueError):
                s.append_agenda(aid,str(uuid4()),"不应复现",mode="normal")