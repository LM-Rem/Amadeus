"""Native #217 isolated component protocol and real SQLite cases; no external calls."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from shutil import copyfile
import sqlite3
from tempfile import TemporaryDirectory
from threading import Event
from unittest import TestCase
from uuid import uuid4

from amadeus.web_memory_component_store import (
    ComponentStore, Ref, _digest, _event, _new_add, _wire,
)

def uid():return str(uuid4())

class ComponentTests(TestCase):
    def setUp(self):
        self.root=Path(self.enterContext(TemporaryDirectory(prefix="amadeus-component-217-")))
        self.pair=uid()
        self.a=self.make("cloud");self.b=self.make("pc")

    def make(self,node):
        s=ComponentStore.initialize(self.root/(node+".sqlite"),self.root/(node+".floor"),pair=self.pair,node=node)
        self.addCleanup(s.close)
        return s

    def turn(self,s,refs=(),op=None,u="合成用户输入",a="合成人物回答"):
        return s.append_turn(op or uid(),u,a,context=s.freeze(refs,mode="normal"),mode="normal")

    def copy(self,from_,to):
        after=to.stats(mode="normal")["received"]
        while True:
            batch=from_.export(after,mode="normal")
            if not batch:return
            after=to.ingest(batch,authenticated_peer=from_.node,mode="normal")

    def sync(self):
        self.copy(self.a,self.b);self.copy(self.b,self.a)

    def status(self,store,ref):
        return store.status(ref,mode="normal")

    def unavailable(self,store,ref):
        self.assertNotEqual(self.status(store,ref),"eligible")
        with self.assertRaisesRegex(ValueError,"component_source_unavailable"):
            store.read(ref,mode="normal")

    def test_independent_user_and_assistant_ancestry_and_persistence(self):
        u0,a0=self.turn(self.a,u="原始记忆");self.sync()
        u1,a1=self.turn(self.b,[a0],u="独立用户来源")
        claim=self.b.append_derived("claim",uid(),"合成提议",context=self.b.freeze([a1],mode="normal"),mode="normal")
        self.sync()
        for s in (self.a,self.b):
            self.assertEqual(s.describe(a1,mode="normal").parents,tuple(sorted([u1,a0])))
            self.assertEqual(s.read(u1,mode="normal"),"独立用户来源")
        self.a.withdraw(uid(),"turn",u0.operation,mode="normal")
        # b is genuinely offline and still uses its earlier observed state.
        u2,a2=self.turn(self.b,[claim],u="第三个独立用户来源")
        self.sync()
        for s in (self.a,self.b):
            for r in (u0,a0,a1,claim,a2):self.unavailable(s,r)
            for r in (u1,u2):self.assertEqual(self.status(s,r),"eligible")
            s.rebuild(mode="normal")
            for r in (u0,a0,a1,claim,a2):self.unavailable(s,r)
            self.assertEqual(self.status(s,u2),"eligible")
        self.a.close();self.a=ComponentStore(self.a.path,self.a.floor,pair=self.pair,node="cloud")
        self.addCleanup(self.a.close)
        self.unavailable(self.a,claim)
        self.assertEqual(self.a.read(u1,mode="normal"),"独立用户来源")

    def test_gaps_hold_additions_withdrawals_apply_immediately_and_replay(self):
        u,a=self.turn(self.a,u="REMOVED-217-SYNTHETIC-BODY")
        first=self.a.export(mode="normal")
        self.b.ingest([first[1]],authenticated_peer="cloud",mode="normal")
        self.assertEqual(self.status(self.b,a),"pending")
        self.assertEqual(self.b.stats(mode="normal")["received"],0)
        self.b.ingest([first[0]],authenticated_peer="cloud",mode="normal")
        self.assertEqual(self.status(self.b,a),"eligible")
        u2,a2=self.turn(self.a,[a])
        self.a.withdraw(uid(),"turn",u.operation,mode="normal")
        rest=self.a.export(2,mode="normal")
        self.b.ingest([rest[-1]],authenticated_peer="cloud",mode="normal")
        self.unavailable(self.b,u);self.unavailable(self.b,a)
        self.b.ingest(list(reversed(rest[:-1])),authenticated_peer="cloud",mode="normal")
        self.assertEqual(self.status(self.b,u2),"eligible");self.unavailable(self.b,a2)
        stamp=self.b.stats(mode="normal")["stamp"]
        self.b.ingest(first,authenticated_peer="cloud",mode="normal")
        self.assertEqual(self.b.stats(mode="normal")["stamp"],stamp)
        self.b.rebuild(mode="normal");self.unavailable(self.b,a)
        self.assertNotIn(b"REMOVED-217-SYNTHETIC-BODY",self.a.path.read_bytes())
        self.assertNotIn(b"REMOVED-217-SYNTHETIC-BODY",self.b.path.read_bytes())

    def test_remote_redaction_before_cause_is_monotone(self):
        u,a=self.turn(self.a)
        packet=self.a.export(mode="normal")
        self.a.withdraw(uid(),"turn",u.operation,mode="normal")
        erased=self.a.export(mode="normal")
        self.assertIsNone(erased[0]["body"]);self.assertIsNone(erased[1]["body"])
        self.b.ingest(erased[:2],authenticated_peer="cloud",mode="normal")
        self.unavailable(self.b,u)
        self.b.ingest(packet,authenticated_peer="cloud",mode="normal")
        self.unavailable(self.b,a)
        self.b.ingest(erased[2:],authenticated_peer="cloud",mode="normal")
        self.b.rebuild(mode="normal");self.unavailable(self.b,u)

    def test_prewithdraw_and_distinct_same_text(self):
        op=uid();self.b.withdraw(uid(),"turn",op,mode="normal")
        self.sync()
        with self.assertRaisesRegex(ValueError,"component_turn_not_eligible"):
            self.turn(self.a,op=op)
        self.assertEqual(self.a.stats(mode="normal")["head"],0)
        u,a=self.turn(self.a);self.sync()
        self.assertEqual(self.status(self.b,a),"eligible")

    def test_peer_direct_missing_and_wrong_version(self):
        op=uid();parent=Ref("user",op,"pc","1"*64)
        x,correct=_new_add(self.pair,"pc",1,"user",op,"真实来源")
        c,child=_new_add(self.pair,"pc",2,"summary",uid(),"错引摘要",[parent])
        self.a.ingest([child],authenticated_peer="pc",mode="normal")
        self.assertEqual(self.status(self.a,c),"pending")
        self.a.ingest([correct],authenticated_peer="pc",mode="normal")
        self.unavailable(self.a,c);self.assertEqual(self.status(self.a,parent),"invalid")
        self.assertEqual(self.a.read(x,mode="normal"),"真实来源")
        self.assertEqual(self.a.describe(x,mode="normal").written_ms,correct["written_ms"])
        self.a.rebuild(mode="normal");self.unavailable(self.a,c)

    def test_cycle_metadata_never_authorizes_redacted_refs(self):
        r=Ref("summary",uid(),"pc","1"*64)
        s=Ref("claim",uid(),"pc","2"*64)
        a=_event(self.pair,"pc",1,uid(),"add",r.wire(),[s.wire()])
        b=_event(self.pair,"pc",2,uid(),"add",s.wire(),[r.wire()])
        self.a.ingest([b,a],authenticated_peer="pc",mode="normal")
        for ref in (r,s):self.unavailable(self.a,ref)
        with self.assertRaisesRegex(ValueError,"component_body_digest"):
            self.a.ingest([{**a,"body":"伪造正文"}],authenticated_peer="pc",mode="normal")

    def test_agenda_concurrent_versions_and_late_update(self):
        subject=uid()
        ra=self.a.append_agenda(subject,uid(),"初始日期A",mode="normal")
        self.sync()
        ua,aa=self.turn(self.a,[ra])
        newa=self.a.append_agenda(subject,uid(),"电脑离线修订A",mode="normal")
        newb=self.b.append_agenda(subject,uid(),"云端离线修订B",mode="normal")
        ub,ab=self.turn(self.b,[newb])
        self.sync()
        winner=max([newa,newb],key=lambda r:r.key)
        loser=newa if winner==newb else newb
        for s in (self.a,self.b):
            self.unavailable(s,ra);self.unavailable(s,aa);self.unavailable(s,loser)
            self.assertEqual(s.inspect_agenda_version(ra,mode="normal").text,"初始日期A")
            self.assertEqual(s.inspect_agenda_version(loser,mode="normal").state,"retired")
            self.assertEqual(self.status(s,winner),"eligible")
            self.assertEqual(self.status(s,ua),"eligible")
        self.a.withdraw(uid(),"agenda_subject",subject,mode="normal");self.sync()
        for s in (self.a,self.b):
            self.unavailable(s,winner);self.unavailable(s,ab)
            with self.assertRaisesRegex(ValueError,"component_source_unavailable"):
                s.inspect_agenda_version(ra,mode="normal")
            s.rebuild(mode="normal");self.unavailable(s,loser)
            with self.assertRaisesRegex(ValueError,"component_agenda_not_eligible"):
                s.append_agenda(subject,uid(),"不能重新启用",mode="normal")

    def test_immutable_op_and_same_sequence_packet_conflict(self):
        u,a=self.turn(self.a)
        packet=self.a.export(mode="normal")
        self.b.ingest(packet,authenticated_peer="cloud",mode="normal")
        stamp=self.b.stats(mode="normal")["stamp"]
        self.b.ingest(packet,authenticated_peer="cloud",mode="normal")
        self.assertEqual(self.b.stats(mode="normal")["stamp"],stamp)
        _,different=_new_add(self.pair,"cloud",1,"user",uid(),"不同事件")
        with self.assertRaisesRegex(ValueError,"component_sequence_conflict"):
            self.b.ingest([different],authenticated_peer="cloud",mode="normal")
        with self.assertRaisesRegex(ValueError,"component_operation_conflict"):
            self.turn(self.b,op=u.operation)
        self.assertEqual(self.b.stats(mode="normal")["stamp"],stamp)
        self.assertEqual(self.b.read(u,mode="normal"),"合成用户输入")
        with self.assertRaisesRegex(ValueError,"component_body_digest"):
            self.b.ingest([{**packet[0],"body":"已改正文"}],authenticated_peer="cloud",mode="normal")
        with self.assertRaisesRegex(ValueError,"component_peer_or_protocol"):
            self.b.ingest(packet,authenticated_peer="pc",mode="normal")

    def test_frozen_context_withdrawal_race_and_private_clear(self):
        u,a=self.turn(self.a);self.sync()
        picked=Event();go=Event()
        def reader():
            f=self.b.freeze([a],mode="normal");picked.set()
            if not go.wait(10):raise RuntimeError("fixture wait")
            return self.b.append_turn(uid(),"测试","拒绝",context=f,mode="normal")
        with ThreadPoolExecutor(max_workers=1) as worker:
            future=worker.submit(reader)
            try:
                self.assertTrue(picked.wait(10));self.a.withdraw(uid(),"turn",u.operation,mode="normal");self.copy(self.a,self.b)
            finally:go.set()
            with self.assertRaisesRegex(ValueError,"stale_component_context"):
                future.result(timeout=10)
        f=self.b.freeze([],mode="normal")
        with self.assertRaisesRegex(ValueError,"ordinary_component_only"):
            self.b.append_turn(uid(),"private","private",context=f,mode="private")
        with self.assertRaisesRegex(ValueError,"stale_component_context"):
            self.b.append_turn(uid(),"不能偷用票据","拒绝",context=f,mode="normal")

    def test_floor_refuses_older_business_file_and_legacy_identity(self):
        u,a=self.turn(self.a)
        self.a.close();backup=self.root/"backup.sqlite";copyfile(self.a.path,backup)
        self.a=ComponentStore(self.a.path,self.a.floor,pair=self.pair,node="cloud");self.addCleanup(self.a.close)
        self.a.withdraw(uid(),"turn",u.operation,mode="normal");self.a.close()
        copyfile(backup,self.a.path)
        with self.assertRaisesRegex(ValueError,"component_floor_mismatch"):
            ComponentStore(self.a.path,self.a.floor,pair=self.pair,node="cloud")
        legacy=self.root/"amf2-s4.sqlite"
        with closing(sqlite3.connect(legacy)) as db:
            db.execute("PRAGMA application_id=0x414D4632");db.execute("PRAGMA user_version=4");db.execute("CREATE TABLE example(v)")
        original=legacy.read_bytes()
        with self.assertRaisesRegex(ValueError,"component_schema_refused"):
            ComponentStore(legacy,self.b.floor,pair=self.pair,node="pc")
        self.assertEqual(legacy.read_bytes(),original)
        with self.assertRaisesRegex(ValueError,"component_new_files_required"):
            ComponentStore.initialize(legacy,self.root/"unknown",pair=self.pair,node="pc")

    def test_page_snapshot_and_precise_source(self):
        users=[]
        for _ in range(4):users.append(self.turn(self.a)[0])
        rev,refs,cursor=self.a.references("user",limit=2,mode="normal")
        self.assertEqual(len(refs),2);self.assertTrue(cursor)
        _,other,next_=self.a.references("user",limit=2,after=cursor,revision=rev,mode="normal")
        self.assertEqual(set((*refs,*other)),set(users));self.assertIsNone(next_)
        self.a.withdraw(uid(),"turn",refs[0].operation,mode="normal")
        with self.assertRaisesRegex(ValueError,"stale_component_page"):
            self.a.references("user",after=cursor,revision=rev,mode="normal")
        self.assertNotIn(refs[0],self.a.references("user",mode="normal")[1])

    def test_long_chain_above_old_cap(self):
        parents=[];first=None;users=[]
        for _ in range(93):
            u,a=self.turn(self.a,parents);first=first or u;users.append(u);parents=[a]
        self.sync()
        self.assertEqual(self.b.stats(mode="normal")["edges"],185)
        self.assertEqual(self.status(self.b,a),"eligible")
        self.b.withdraw(uid(),"turn",first.operation,mode="normal");self.sync()
        self.unavailable(self.a,a)
        for r in users[1:]:self.assertEqual(self.status(self.a,r),"eligible")

    def test_recent_true_records_bound_revision_and_independent_user(self):
        u1,a1=self.turn(self.a);self.sync()
        u2,a2=self.turn(self.b,[a1]);self.sync()
        r,pairs=self.a.recent_turns(mode="normal",limit=2)
        self.assertEqual([x[1].ref for x in pairs],[a2,a1])
        self.assertEqual(pairs[0][0].text,"合成用户输入")
        self.assertEqual(pairs[0][1].parents,tuple(sorted([a1,u2])))
        self.a.withdraw(uid(),"turn",u1.operation,mode="normal")
        with self.assertRaisesRegex(ValueError,"stale_component_context"):
            self.a.freeze([u2],mode="normal",revision=r)
        self.assertFalse(self.a.recent_turns(mode="normal")[1])
        self.assertEqual(self.a.read(u2,mode="normal"),"合成用户输入")

    def test_trusted_recorded_timestamp_is_immutable_and_history_is_inspectable(self):
        subject=uid()
        r,e=_new_add(self.pair,"pc",1,"agenda",uid(),"旧日程版本",agenda=[subject,1],
            recorded_ms=1600000000000,written_ms=1800000000000)
        self.a.ingest([e],authenticated_peer="pc",mode="normal")
        self.assertEqual(self.a.describe(r,mode="normal").recorded_ms,1600000000000)
        changed={**e,"recorded_ms":1600000000001}
        changed["seal"]=_digest({k:v for k,v in changed.items() if k not in ("seal","body")})
        with self.assertRaisesRegex(ValueError,"component_body_digest"):
            self.a.ingest([changed],authenticated_peer="pc",mode="normal")
        newer=self.a.append_agenda(subject,uid(),"新日程版本",mode="normal")
        rev,found,cursor=self.a.agenda_versions(subject,mode="normal",limit=1)
        self.assertEqual(found[0].ref,newer)
        self.assertIsNotNone(cursor)
        rev2,old,tail=self.a.agenda_versions(subject,mode="normal",after=cursor,revision=rev)
        self.assertEqual(rev,rev2);self.assertEqual(old[0].ref,r)
        self.assertEqual(old[0].text,"旧日程版本");self.assertEqual(old[0].state,"retired")
        self.assertIsNone(tail)
        with self.assertRaisesRegex(ValueError,"component_source_unavailable"):
            self.a.freeze([r],mode="normal")
        self.a.withdraw(uid(),"agenda_subject",subject,mode="normal")
        self.assertFalse(self.a.agenda_versions(subject,mode="normal")[1])
        self.a.rebuild(mode="normal")
        self.assertFalse(self.a.agenda_versions(subject,mode="normal")[1])
