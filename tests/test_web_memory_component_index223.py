"""Isolated s5 lexical projection; real SQLite stores, no model/API or user data."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from uuid import uuid4

from amadeus.web_memory_component_store import ComponentStore, _new_add
from amadeus.web_memory_component_index import ComponentMemoryIndex
from amadeus.web_cognition_projection import ComponentCognition
from amadeus.web_component_evidence_reply import _working_id


def uid():return str(uuid4())


class IndexTests(TestCase):
    def setUp(self):
        self.root=Path(self.enterContext(TemporaryDirectory(prefix="amadeus-component-223-")))
        self.pair=uid();self.a=self.make("cloud");self.b=self.make("pc")
        self.idx=ComponentMemoryIndex.initialize(self.root/"derived.sqlite",self.a);self.addCleanup(self.idx.close)

    def make(self,node):
        p=self.root/node
        s=ComponentStore.initialize(p,p.with_suffix(".floor"),pair=self.pair,node=node)
        self.addCleanup(s.close);return s

    def turn(self,u,a="うん。｜合成。",*,store=None,parents=()):
        store=store or self.a
        return store.append_turn(uid(),u,a,context=store.freeze(parents,mode="normal"),mode="normal")

    def sync(self,source,dest):
        at=dest.stats(mode="normal")["received"]
        while packet:=source.export(at,mode="normal"):
            at=dest.ingest(packet,authenticated_peer=source.node,mode="normal")

    def query(self,q,**options):
        return self.idx.retrieve(q,mode="normal",**options)

    def test_roles_and_old_exact_evidence_generic_unknown_omit(self):
        u,a=self.turn("玄鸟标片在蓝盒。 SYNTHETIC-OLD-MARKER","はい。｜凤凰标片在绿盒。")
        ambiguous,other=self.turn("凤凰标片不在绿盒。","そうね。｜好的。")
        self.turn("你好！")
        self.assertEqual(self.query("玄鸟 标片？",roles=("user",)).refs,(u,))
        self.assertEqual(self.query("凤凰标片",roles=("assistant",)).refs,(a,))
        self.assertEqual(self.query("凤凰标片",roles=("user",)).refs,(ambiguous,))
        self.assertFalse(self.query(["你好！","红狐探针"]).refs)
        one=self.query(["你好！","玄鸟标片"],limit=1)
        self.assertEqual(one.refs,(u,))
        self.assertEqual(self.a.freeze(one.refs,mode="normal",revision=one.revision).records[0][0],u)
        self.assertNotIn(b"SYNTHETIC-OLD-MARKER",self.idx.path.read_bytes())
        old=self.idx.stats()
        self.idx.close();self.idx=ComponentMemoryIndex(old_path:=self.root/"derived.sqlite",self.a);self.addCleanup(self.idx.close)
        self.assertEqual(self.query("玄鸟标片").refs,(u,))
        self.assertEqual(self.idx.stats()["rebuilds"],old["rebuilds"])

    def test_append_delta_withdraw_and_replay_derived_never_returned(self):
        self.idx.refresh(mode="normal")
        u,a=self.turn("红铜罗盘")
        self.assertEqual(self.query("红铜罗盘").refs,(u,))
        no=self.idx.stats();self.assertEqual(no["deltaRows"],2);self.assertEqual(no["rebuilds"],1)
        self.sync(self.a,self.b)
        u2,a2=self.turn("我后来放进木盒。","はい。｜红铜罗盘后来被收好。",store=self.b,parents=(a,))
        self.sync(self.b,self.a)
        r=self.query("红铜罗盘")
        self.assertEqual(set(r.refs),{u,a2})
        self.assertEqual(self.idx.stats()["deltaRows"],4)
        stale=self.b.export(mode="normal")
        self.b.withdraw(uid(),"turn",u.operation,mode="normal")
        self.sync(self.b,self.a)
        self.assertFalse(self.query("红铜罗盘").refs)
        self.assertGreater(self.idx.stats()["rebuilds"],1)
        self.a.ingest(stale,authenticated_peer="pc",mode="normal")
        self.assertFalse(self.query("红铜罗盘").refs)
        self.assertEqual(self.query("木盒").refs,(u2,))
        with self.assertRaisesRegex(ValueError,"stale_component_context"):
            self.a.freeze(r.refs,mode="normal",revision=r.revision)

    def test_late_gap_invalidates_partial_and_releases_remaining(self):
        u,e1=_new_add(self.pair,"pc",1,"user",uid(),"云丝图标")
        u2,e2=_new_add(self.pair,"pc",2,"user",uid(),"旧日回忆")
        self.a.ingest([e2],authenticated_peer="pc",mode="normal")
        self.assertFalse(self.query("旧日回忆").refs)
        self.a.ingest([e1],authenticated_peer="pc",mode="normal")
        self.assertEqual(self.query("旧日回忆").refs,(u2,))
        self.assertEqual(self.idx.stats()["rebuilds"],2)

    def test_retired_agenda_not_current_and_private_clear(self):
        subject=uid();old=self.a.append_agenda(subject,uid(),"月光会议一月九日",mode="normal")
        self.assertEqual(self.query("一月九日").refs,(old,))
        new=self.a.append_agenda(subject,uid(),"月光会议一月十日",mode="normal")
        self.assertFalse(self.query("一月九日").refs)
        self.assertEqual(self.query("一月十日").refs,(new,))
        self.assertEqual(self.a.inspect_agenda_version(old,mode="normal").text,"月光会议一月九日")
        with self.assertRaisesRegex(ValueError,"ordinary_component_index_only"):
            self.idx.retrieve("月光会议",mode="private")
        self.assertFalse(self.idx.stats()["ready"])
        with self.assertRaisesRegex(ValueError,"component_index_schema"):
            ComponentMemoryIndex(self.root/"pc",self.a)  # path identity refusal without write
        self.assertEqual(self.query("月光会议").refs,(new,))

    def test_derived_claim_review_and_summary_exact_only(self):
        u,a=self.turn("我长期喜欢木质拼图。")
        c=ComponentCognition(self.a)
        prop=c.after_commit(u,a,stream="web",allowed=True)[0]["proposal"]
        self.assertFalse(self.query("木质拼图",roles=("claim",),include_claims=True).refs)
        grant=c.review(prop,decision="approve",allowed=True)
        self.assertEqual(self.query("木质拼图",roles=("claim",),include_claims=True).refs,(grant,))
        c.revoke_grant(grant,allowed=True)
        self.assertFalse(self.query("木质拼图",roles=("claim",),include_claims=True).refs)
        raw,_=self.turn("下一步：完成陶瓷壳样机")
        good=self.a.append_derived("summary",_working_id("web",raw),"amadeus-working-v1:web",
                                   context=self.a.freeze([raw],mode="normal"),mode="normal")
        fake=self.a.append_derived("summary",uid(),"完成陶瓷壳样机",
                                   context=self.a.freeze([raw],mode="normal"),mode="normal")
        self.assertFalse(self.query("陶瓷壳",roles=("summary",)).refs)
        self.assertEqual(self.query("陶瓷壳",roles=("summary",),approved_summaries=(good,),stream="web").refs,(good,))
        with self.assertRaisesRegex(ValueError,"unproven_working_extract"):
            self.query("陶瓷壳",roles=("summary",),approved_summaries=(fake,),stream="web")
        self.assertFalse(self.idx.stats()["ready"])

    def test_same_revision_required_after_selection(self):
        u,a=self.turn("青竹旗帜")
        derived=self.idx._derived
        def changed(*args):
            self.a.withdraw(uid(),"turn",u.operation,mode="normal")
            return derived(*args)
        with patch.object(self.idx,"_derived",side_effect=changed):
            with self.assertRaisesRegex(ValueError,"stale_component_index_context"):
                self.query("青竹旗帜")
        self.assertFalse(self.idx.stats()["ready"])
        self.assertFalse(self.query("青竹旗帜").refs)

    def test_old_record_above_latest_slice(self):
        first,_=self.turn("罕见辉石玻璃在第二柜")
        for seq in range(120):
            self.turn(f"例行报告 {seq}")
        r=self.query("辉石玻璃")
        self.assertEqual(r.refs,(first,))
        self.assertLess(r.scanned,self.a.stats(mode="normal")["components"])

    def test_precise_date_identifier_and_word_boundary(self):
        a=self.a.append_agenda(uid(),uid(),"例会 2026-12-26",mode="normal")
        self.turn("catapult not concatenate 1272026-12-260")
        self.assertEqual(self.query("2026-12-26",roles=("agenda",)).refs,(a,))
        self.assertFalse(self.query("cat",roles=("user",)).refs)
        self.assertFalse(self.query("2026-12-26",roles=("user",)).refs)
