"""Isolated evidence index, stale/withdrawal/rebuild gates and bounded pool tests."""
from contextlib import closing
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from uuid import uuid4

from amadeus import web_memory_retrieval_index as index
from amadeus.web_chat_withdrawal import init_candidate
from amadeus.web_provider_service import _Pair
from research.clients.web_memory_index202_bench import populate,NEEDLES


class RetrievalIndexTests(TestCase):
    def setUp(self):
        self.base=Path(self.enterContext(TemporaryDirectory()))
        self.a=init_candidate(self.base/"a","cloud");self.addCleanup(self.a.stop)
        self.b=init_candidate(self.base/"b","pc");self.addCleanup(self.b.stop)
        self.ix=index.AMF2RetrievalIndex(self.a);self.addCleanup(self.ix.clear)

    def chat(self,s):
        op=str(uuid4());self.a.finish(self.a.prepare(s,max_turns=0,max_agenda=0),op,"はい。｜助手说的秘密不是检索原文。")
        return op

    def test_source_lookup_is_whole_history_and_no_raw_sidecar(self):
        q="冷杉色谱";old=self.chat(q+"在三号架。")
        for i in range(8):self.chat("合成背景编号"+str(i))
        files=sorted(p.name for p in (self.base/"a").iterdir())
        self.ix.rebuild(mode="normal",batch=3)
        r=self.ix.search([q],mode="normal")
        self.assertEqual([h.op_id for h in r.hits],[old])
        self.assertIn("三号架",r.hits[0].quote)
        self.assertFalse(self.ix.search(["助手说的秘密"],mode="normal").hits)
        self.assertEqual(files,sorted(p.name for p in (self.base/"a").iterdir()))
        self.assertNotIn("冷杉","".join(self.ix._db.iterdump()))
        self.assertTrue(all(not v[2] for v in self.ix._db.execute("PRAGMA database_list")))

    def test_native_metadata_lookup_uses_indexed_node_operation_keys(self):
        op=self.chat("查询计划合成样本")
        with closing(self.a.store._open()) as db:
            plans=[r[3] for r in db.execute("EXPLAIN QUERY PLAN "+index._NATIVE_LOOKUP,(op,op))]
        self.assertTrue(any("SEARCH e USING INTEGER PRIMARY KEY" in q for q in plans),plans)
        self.assertGreaterEqual(sum("node=? AND op_id=?" in q for q in plans),2,plans)

    def test_source_withdrawn_on_peer_stale_index_and_old_packet(self):
        oid=self.chat("余弦样本试件");self.b.store.ingest(self.a.store.export(0))
        self.ix.rebuild(mode="normal")
        self.assertTrue(self.ix.search(["余弦样本"],mode="normal").hits)
        saved=self.a.store.export(0);self.b.withdraw(str(uuid4()),oid)
        self.a.store.ingest(self.b.store.export(0))
        with self.assertRaisesRegex(ValueError,"stale_rebuild"):self.ix.search(["余弦样本"],mode="normal")
        self.assertEqual(self.ix.stats()["sqliteBytes"],0)
        self.b.store.ingest(saved);self.a.rebuild_checked()
        self.ix.rebuild(mode="normal");self.assertFalse(self.ix.search(["余弦样本"],mode="normal").hits)

    def test_inherited_agenda_reschedule_filters_original_quote_after_rebuild(self):
        aid=str(uuid4());self.a.state("agenda",{"op_id":aid,"title":"白盒安排","date":"2030-04-02"})
        src=str(uuid4());self.a.finish(self.a.prepare("轮轴余量复查",max_turns=0,max_agenda=1),src,"うん。｜合成。")
        self.ix.rebuild(mode="normal")
        self.assertEqual(self.ix.search(["轮轴余量"],mode="normal").hits[0].op_id,src)
        self.a.state("agenda",{"op_id":str(uuid4()),"id":aid,"title":"黑盒安排","date":"2030-04-03"})
        self.ix.rebuild(mode="normal")
        self.assertFalse(self.ix.search(["轮轴余量"],mode="normal").hits)
        self.assertNotIn("白盒安排",[h.quote for h in self.ix.search(["白盒安排"],mode="normal").hits])
        self.assertEqual(self.ix.search(["黑盒安排"],mode="normal").hits[0].source_id,aid)

    def test_change_during_build_and_rollback(self):
        for i in range(4):self.chat("显微组件"+str(i))
        self.assertFalse(self.ix.build_step(mode="normal",batch=2)["ready"])
        with self.assertRaisesRegex(ValueError,"build_required"):self.ix.search(["显微组件"],mode="normal")
        self.chat("中途加入")
        with self.assertRaisesRegex(ValueError,"stale_rebuild"):self.ix.build_step(mode="normal",batch=2)
        self.ix.rebuild(mode="normal")
        self.a.ledger.current=replace(self.a.ledger.current,head_floor=self.a.store.head()+3)
        with self.assertRaisesRegex(ValueError,"stale_local_context"):self.ix.search(["显微组件"],mode="normal")
        self.assertFalse(self.ix.stats()["ready"])

    def test_caps_and_private_erase_are_fail_closed(self):
        legacy=_Pair(self.base/"old.db","cloud");self.addCleanup(legacy.stop)
        with self.assertRaisesRegex(ValueError,"explicit_amf2"):index.AMF2RetrievalIndex(legacy)
        self.chat("天蓝青铜") ;self.chat("朱红陶瓷")
        with patch.object(index,"_MAX_EVENTS",1):
            with self.assertRaisesRegex(ValueError,"event_cap"):self.ix.rebuild(mode="normal")
        with patch.object(index,"_MAX_POSTINGS",1):
            with self.assertRaisesRegex(ValueError,"posting_cap"):self.ix.rebuild(mode="normal")
        self.assertEqual(self.ix.stats()["sqliteBytes"],0)
        self.ix.rebuild(mode="normal")
        with self.assertRaisesRegex(ValueError,"ordinary_memory"):self.ix.search(["红陶"],mode="private")
        self.assertEqual(self.ix.stats()["sqliteBytes"],0)

    def test_revalidate_source_location_and_text_at_query(self):
        oid=self.chat("年轮试样");self.ix.rebuild(mode="normal")
        self.ix._db.execute("UPDATE doc SET op='synthetic-wrong-locator'")
        with self.assertRaisesRegex(ValueError,"source_unavailable"):
            self.ix.search(["年轮"],mode="normal")
        self.assertFalse(self.ix.stats()["ready"])

    def test_common_term_pool_flags_and_rare_old_item(self):
        truth=populate(self.a,260)
        self.ix.rebuild(mode="normal")
        broad=self.ix.search(["记录读数"],mode="normal");self.assertTrue(broad.partial)
        self.assertLessEqual(broad.reranked,index._RERANK)
        rare=self.ix.search([NEEDLES[0]],mode="normal")
        self.assertEqual(rare.hits[0].op_id,truth[NEEDLES[0]])
        self.assertLessEqual(sum(map(lambda h:len(h.quote),rare.hits)),880)
