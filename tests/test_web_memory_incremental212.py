"""Only isolated synthetic native AMF2. No real user DB, transport or provider."""
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from dataclasses import replace
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from uuid import uuid4

from amadeus.web_chat_withdrawal import init_candidate
from amadeus.web_memory_rag_amf2 import AMF2MemoryRAG
from amadeus.web_memory_incremental_index import AMF2IncrementalIndex
from research.clients.web_memory_index212_bench import event,run


def op():return str(uuid4())


class IncrementalTests(TestCase):
    def setUp(self):
        d=Path(self.enterContext(TemporaryDirectory()))
        self.a=init_candidate(d/"a","cloud");self.addCleanup(self.a.stop)
        self.b=init_candidate(d/"b","pc");self.addCleanup(self.b.stop)
        self.idx=AMF2IncrementalIndex(self.a);self.addCleanup(self.idx.clear)
        self.rag=AMF2MemoryRAG(self.a)
    def write(self,t,p=None,oid=None):
        p=p or self.a;oid=oid or op()
        p.finish(p.prepare(t,max_turns=0,max_agenda=0),oid,"うん。｜模型补充而非用户证据。")
        return oid
    def sync(self):
        self.a.store.ingest(self.b.store.export(self.a.store.received()))
        self.b.store.ingest(self.a.store.export(self.b.store.received()))
    def build(self):return self.idx.rebuild(mode="normal",batch=2)
    def refresh(self):return self.idx.refresh(mode="normal")
    def report(self,q="玄鸟标片"):
        return self.idx.search_report(self.rag,[q],mode="normal")
    def clear_check(self):
        self.assertFalse(self.idx.stats()["ready"]);self.assertEqual(self.idx.stats()["sqliteBytes"],0)
    def reject(self):
        with self.assertRaisesRegex(ValueError,"index_stale_rebuild_required"):self.refresh()
        self.clear_check()

    def test_local_peer_and_clean_batch_patch_not_rebuild(self):
        self.build();self.write("旧库存记录");self.write("玄鸟标片放在二号盒",self.b);self.sync()
        self.assertEqual(self.refresh()["lastDeltaRows"],2);self.assertEqual(self.refresh()["lastDeltaRows"],0)
        self.assertEqual(len(self.report().hits),1);self.assertFalse(self.report("模型补充").hits)
        self.assertLessEqual(self.idx.stats()["postings"],1_500_000)
        ref=AMF2IncrementalIndex(self.a);self.addCleanup(ref.clear);ref.rebuild(mode="normal")
        self.assertEqual(self.idx.search(["玄鸟"],mode="normal").hits,ref.search(["玄鸟"],mode="normal").hits)
        self.assertEqual(list(self.idx._db.execute("select * from freq order by k")),
                         list(ref._db.execute("select * from freq order by k")))

    def test_indexed_report_authoritative_finish_and_peer_withdrawal(self):
        orig=self.write("玄鸟标片放在二号盒。");self.build()
        report=self.report();h,=report.hits
        forged=replace(report,hits=(replace(h,quote="伪造片段"),))
        job=self.rag.prepare(forged,"回顾玄鸟标片",mode="normal")
        ctx=self.rag.model_input(job,mode="normal",route="pc_local")
        self.assertEqual(ctx.input_turns,(orig,));self.assertIn("二号盒",ctx.system_prompt)
        self.assertNotIn("伪造片段",ctx.system_prompt)
        child=op();self.rag.finish(job,child,"はい。｜带凭据的合成回答。")
        self.assertEqual(self.refresh()["lastDeltaRows"],1);self.sync()
        packet=self.a.store.export(0);self.assertEqual(packet[-1]["body"]["history"],[orig])
        job=self.rag.prepare(self.report(),"再次核对",mode="normal")
        self.b.withdraw(op(),orig);self.sync();self.reject()
        with self.assertRaisesRegex(ValueError,"stale_input_sources"):
            self.rag.finish(job,op(),"いいえ。｜不能写入。")
        self.b.store.ingest(packet);self.build();self.assertFalse(self.report().hits)
        for p in (self.a,self.b):
            ev={e["op_id"]:e for e in (p.store.export(0) if p is self.a else packet)}
            if p is self.a:
                self.assertIsNone(ev[orig]["body"]);self.assertEqual(ev[child]["body"]["clipped_by"],orig)
            else:
                peer=AMF2IncrementalIndex(p);self.addCleanup(peer.clear);peer.rebuild(mode="normal")
                self.assertFalse(peer.search(["玄鸟标片"],mode="normal").hits)

    def test_replay_which_withdraws_with_simultaneous_clean_insert(self):
        one=event(1,"旧紫绸探头");self.a.store.ingest([one]);self.build()
        self.a.store.ingest([{**one,"body":None},event(2,"新的青铜探头")])
        self.reject();self.build()
        self.assertFalse(self.report("紫绸探头").hits)
        self.assertEqual(self.report("青铜探头").hits[0].op_id,event(2,"")["op_id"])

    def test_same_op_duplicate_or_late_partial_parent_requires_rebuild(self):
        old=self.write("原子薄膜");self.build()
        self.write("原子薄膜",self.b,old);self.sync();self.reject()
        self.build()
        delayed=event(3,"蛋白支架")
        orphan=event(2,"云纹架尺",history=(delayed["op_id"],))
        self.a.store.ingest([orphan]);self.refresh();self.assertFalse(self.report("云纹架尺").hits)
        self.a.store.ingest([delayed]);self.reject();self.build();self.assertTrue(self.report("云纹架尺").hits)

    def test_agenda_revision_and_same_cursor_rebuild(self):
        aid=op();self.a.state("agenda",{"op_id":aid,"title":"白桦试验","date":"2030-01-05"})
        src=op();self.a.finish(self.a.prepare("复查合成微光架",max_turns=0,max_agenda=1),src,"はい。｜合成。")
        self.build();self.assertTrue(self.report("微光架").hits)
        self.a.state("agenda",{"op_id":op(),"id":aid,"title":"黑桦试验","date":"2030-01-06"})
        self.reject();self.build();self.assertFalse(self.report("微光架").hits)
        self.a.rebuild_checked();self.reject()

    def test_delta_cap_midbuild_and_rollback(self):
        self.build()
        for first in range(1,258,50):
            self.a.store.ingest([event(i,"泽柳试样") for i in range(first,min(258,first+50))])
        self.reject()
        self.assertFalse(self.idx.build_step(mode="normal",batch=2)["ready"])
        self.a.store.ingest([event(258,"新试样")])
        with self.assertRaisesRegex(ValueError,"stale_rebuild"):self.idx.build_step(mode="normal")
        self.build();self.a.ledger.current=replace(self.a.ledger.current,in_floor=900)
        with self.assertRaisesRegex(ValueError,"stale_local_context"):self.refresh()
        self.clear_check()

    def test_partial_build_internal_failure_and_lifecycle(self):
        self.write("微光支架");self.build();self.write("桥面支架")
        with patch.object(self.idx,"_add_span",side_effect=sqlite3.OperationalError("synthetic capacity")):
            with self.assertRaises(sqlite3.OperationalError):self.refresh()
        self.clear_check();self.build()
        with self.assertRaisesRegex(ValueError,"same_amf2"):self.idx.search_report(AMF2MemoryRAG(self.b),["支架"],mode="normal")
        with self.assertRaisesRegex(ValueError,"ordinary_memory"):self.idx.search_report(self.rag,["微光"],mode="private")
        self.clear_check()

    def test_changed_between_pick_and_proof_is_never_adopted(self):
        self.write("玄鸟标片");self.build();search=self.idx.search
        def change(*a,**kw):
            r=search(*a,**kw);self.write("并发新输入");return r
        with patch.object(self.idx,"search",side_effect=change):
            with self.assertRaisesRegex(ValueError,"stale_memory_context"):self.report()
        self.clear_check()
        self.build();r=self.report();self.rag.clear()
        with self.assertRaisesRegex(ValueError,"stale_memory_receipt"):self.rag.prepare(r,"核对",mode="normal")

    def test_discovery_vs_generation_quality_and_empty_negative(self):
        self.write("我看过白釉瓷碗");self.write("你好");self.build()
        self.assertTrue(self.idx.search(["你好"],mode="normal").hits)
        self.assertFalse(self.report("你好").hits);self.assertFalse(self.report("白釉瓷瓶").hits)
        with self.assertRaisesRegex(ValueError,"no_verifiable_memory"):self.rag.prepare(self.report("你好"),"闲聊",mode="normal")
        for n in (0,1000):
            counts=run(n);self.assertEqual(counts["exactTop1"],6);self.assertEqual(counts["nonRecallFalseHits"],0)

    def test_punctuated_smalltalk_is_not_recall_in_a_small_library(self):
        self.write("你好！");self.write("今晚的天气不错。");self.write("玄鸟标片藏在二号盒！");self.build()
        for q in ("你好！", "天气不错。"):
            with self.subTest(q=q):
                self.assertTrue(self.idx.search([q],mode="normal").hits)  # owner discovery, not generation
                self.assertFalse(self.report(q).hits)
        self.assertTrue(self.report("玄鸟标片？").hits)
        self.write("天气不错");self.refresh()
        selected=self.idx.search_report(self.rag,["天气不错", "玄鸟标片？"],mode="normal",limit=1)
        self.assertEqual(len(selected.hits),1);self.assertIn("二号盒",selected.hits[0].quote)

    def test_pc_index_suppresses_cloud_withdraw_in_flight_and_after_replay(self):
        src=self.write("纸鸢图标放在第二个抽屉。");self.sync()
        stale=self.a.store.export(0)
        pc_index=AMF2IncrementalIndex(self.b);self.addCleanup(pc_index.clear)
        pc_index.rebuild(mode="normal");pc_memory=AMF2MemoryRAG(self.b)
        selected=Event();resume=Event();ordinary=pc_index.search
        def pause_after_read(*a,**kw):
            result=ordinary(*a,**kw)
            if not result.hits:raise AssertionError("fixture_not_found")
            selected.set()
            if not resume.wait(10):raise AssertionError("synchronization_timeout")
            return result
        with patch.object(pc_index,"search",side_effect=pause_after_read), ThreadPoolExecutor(max_workers=1) as worker:
            pending=worker.submit(pc_index.search_report,pc_memory,["纸鸢图标"],mode="normal")
            try:
                self.assertTrue(selected.wait(10))
                self.a.withdraw(op(),src);self.sync()
            finally:resume.set()
            with self.assertRaisesRegex(ValueError,"stale_memory_context|index_stale_rebuild_required"):
                pending.result(timeout=10)
        self.assertFalse(pc_index.stats()["ready"])
        self.b.store.ingest(stale)
        pc_index.rebuild(mode="normal")
        self.assertFalse(pc_index.search_report(pc_memory,["纸鸢图标"],mode="normal").hits)
