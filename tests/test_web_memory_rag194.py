"""Verified ordinary AMF1 fixtures only. No real data, remote service or model."""
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import json
import unittest
from uuid import UUID, uuid4, uuid5, NAMESPACE_URL

from amadeus import web_memory_rag as m
from amadeus.web_provider_service import _Pair
from amadeus.web_replica import _digest_json


class LocalRagTests(unittest.TestCase):
    def setUp(self):
        root=TemporaryDirectory();self.addCleanup(root.cleanup);self.path=Path(root.name)
        self.pair=self.open("cloud")
        self.rag=m.LocalMemoryRAG(self.pair)

    def open(self,node):
        p=_Pair(self.path/(node+".db"),node)
        self.addCleanup(p.stop)
        p.store._anchor=None;p.store._clock=lambda:1893456000000
        return p

    def chat(self,text,*,refs=(),answer="はい。｜仅为合成模型答复。"):
        op=str(uuid4())
        self.pair.state("_computed_chat_with_sources",("test-model",{"text":text,"op_id":op},answer,refs))
        return op

    def agenda(self,title,aid=None):
        op=str(uuid4())
        data={"op_id":op,"title":title,"date":"2030-03-15"}
        if aid:data["id"]=aid
        self.pair.state("agenda",data)
        return op

    def search(self,*qs,**kw):
        return self.rag.search(qs,mode="normal",**kw)

    def test_hybrid_ranking_stable_original_citations_and_dates(self):
        self.chat("观察纸桥，第二次记录回声。")
        exact=self.chat("实验记录：纸桥回声已经测完。")
        self.chat(" unrelated concatenate 数据。")
        aid=self.agenda("合成样本复查")
        r=self.search("纸桥回声")
        self.assertEqual(r.hits[0].op_id,exact)
        self.assertEqual(r.hits[0].source_id,str(uuid5(NAMESPACE_URL,"amadeus:w6:"+exact+":user")))
        self.assertEqual([h.origin for h in r.hits],["cloud","cloud"])
        self.assertEqual(len(r.hits),2)
        self.assertEqual(self.search("cat").hits,())
        a=self.search("2030-03-15").hits[0]
        self.assertEqual((a.kind,a.source_id,a.quote,a.date),("agenda",aid,"合成样本复查","2030-03-15"))
        exported=r.public()
        self.assertNotIn("_proof",exported)
        self.assertEqual(json.loads(json.dumps(exported,ensure_ascii=False)),exported)

    def test_dedup_and_recency_and_assistant_is_not_a_user_fact(self):
        self.chat("这是顺序相同的 evidence。")
        last=self.chat("这是顺序相同的 evidence。")
        other=self.chat("evidence 对比。")
        self.chat("无关的普通话。",answer="です。｜某个永久蓝色邮筒。")
        self.assertEqual(self.search("蓝色邮筒").hits,())
        self.assertEqual([h.op_id for h in self.search("evidence").hits],[other,last])

    def test_mode_exit_discards_receipts_and_cursors(self):
        self.chat("合成工艺甲");self.chat("合成工艺乙")
        with patch.object(m,"_PAGE",1):
            r=self.search("合成工艺")
            self.assertTrue(r.partial)
            self.rag.clear()
            with self.assertRaisesRegex(ValueError,"stale_memory_receipt"):
                self.search("合成工艺",cursor=r.cursor)
            with self.assertRaisesRegex(ValueError,"stale_memory_receipt"):
                self.rag.generation_context(r,mode="normal")

    def test_mode_exit_while_searching_or_preparing_never_returns_stale_text(self):
        self.agenda("合成工艺甲")
        report=self.search("合成工艺")
        read=m._verify_and_read
        def revoke_before(pair,f):
            self.rag.clear()
            return read(pair,f)
        with patch.object(m,"_verify_and_read",side_effect=revoke_before):
            with self.assertRaisesRegex(ValueError,"stale_memory_receipt"):self.search("合成工艺")
        report=self.search("合成工艺")
        def revoke_after(pair,f):
            result=read(pair,f)
            self.rag.clear()
            return result
        with patch.object(m,"_verify_and_read",side_effect=revoke_after):
            with self.assertRaisesRegex(ValueError,"stale_memory_receipt"):
                self.rag.generation_context(report,mode="normal")

    def test_private_stateless_and_malformed_never_touch_pair(self):
        with patch.object(m,"_verify_and_read",side_effect=AssertionError):
            for mode in ("private","stateless","",None):
                with self.assertRaises(ValueError):self.rag.search(["合成"],mode=mode)
                with self.assertRaises(ValueError):self.rag.generation_context(None,mode=mode)
            for qs in ([],[""],["a"*65],True,["a"]*4,["a"+"\n"+"b"],["!"]):
                with self.assertRaises(ValueError):self.rag.search(qs,mode="normal")

    def test_excerpts_original_char_budget_and_model_byte_budget(self):
        raw="开"*300+"蓝色风铃"+"收"*220
        self.chat(raw)
        r=self.search("蓝色风铃",char_budget=128)
        self.assertTrue(0<len(r.hits[0].quote)<=128)
        self.assertIn(r.hits[0].quote,raw)
        self.assertIn("蓝色风铃",r.hits[0].quote)
        aid=self.agenda("蓝色风铃东侧演练")
        r=self.search("蓝色风铃")
        forged=replace(r,hits=(replace(r.hits[0],quote="不应进入模型的伪造引用"),))
        ctx=self.rag.generation_context(forged,mode="normal")
        self.assertIn("蓝色风铃东侧演练",ctx.text)
        self.assertNotIn("不应进入",ctx.text)
        self.assertNotIn("开开",ctx.text)
        self.assertEqual(ctx.input_versions,((aid,"cloud",aid),))
        self.assertEqual(ctx.utf8_bytes,len(ctx.text.encode()))
        self.assertEqual(ctx.chars,len(ctx.text))
        small=self.rag.generation_context(r,mode="normal",byte_budget=128)
        self.assertLessEqual(small.utf8_bytes,128)
        only=self.search("收收")
        self.assertEqual(self.rag.generation_context(only,mode="normal").input_versions,())
        self.assertEqual(self.rag.generation_context(only,mode="normal").text,"")
        with self.assertRaises(ValueError):m.LocalMemoryRAG(self.pair).generation_context(r,mode="normal")

    def test_cross_node_reschedule_withdrawal_and_old_packet_replay(self):
        aid=self.agenda("荧光演习")
        pc=self.open("pc");packet=self.pair.store.export(0);pc.store.ingest(packet)
        self.chat("上次荧光演习的原始讨论",refs=((aid,"cloud",aid),))
        oldr=self.search("荧光演习")
        self.assertEqual(len(oldr.hits),2)
        pc.store._clock=lambda:1893456001000
        pc.state("agenda",dict(op_id=str(uuid4()),id=aid,title="新题暗房",date="2030-03-16"))
        self.pair.store.ingest(pc.store.export(0))
        with self.assertRaisesRegex(ValueError,"stale_memory_context"):
            self.rag.generation_context(oldr,mode="normal")
        self.assertEqual(self.search("荧光演习").hits,())
        revised,=self.search("暗房").hits
        self.assertEqual(revised.origin,"pc")
        self.assertNotEqual(revised.op_id,aid)
        pc.state("delete",dict(op_id=str(uuid4()),id=aid))
        latest=self.search("新题暗房")
        self.pair.store.ingest(pc.store.export(1))
        self.pair.store.ingest(pc.store.export(0))
        with self.assertRaises(ValueError):self.rag.generation_context(latest,mode="normal")
        self.assertFalse(self.search("荧光演习","暗房").hits)
        self.assertFalse(m.LocalMemoryRAG(pc).search(["荧光演习","暗房"],mode="normal").hits)

    def test_cursor_rejects_other_queries_revisions_and_pair_rollback(self):
        for i in range(5):self.chat("天文笔记"+str(i))
        with patch.object(m,"_PAGE",2):
            r=self.search("天文")
            self.assertTrue(r.partial)
            with self.assertRaisesRegex(ValueError,"stale_memory_cursor"):
                self.search("恶意",cursor=r.cursor)
            self.chat("无关普通输入")
            with self.assertRaisesRegex(ValueError,"stale_memory_cursor"):
                self.search("天文",cursor=r.cursor)
            with self.assertRaises(ValueError):self.rag.generation_context(r,mode="normal")
        self.pair.ledger.current=replace(self.pair.ledger.current,head_floor=self.pair.store.head()+1)
        with self.assertRaisesRegex(ValueError,"stale_local_context"):self.search("天文")

    def test_oldest_hit_beyond_4096_with_bounded_keyset_rounds(self):
        # Validated AMF1 wire events, 50/event batches like a real peer; no direct DB fabrication.
        events=[]
        for i in range(1,4098):
            text="最老一条：合成罗盘刻度" if i==1 else "合成噪声记录编号"+str(i)
            op=str(UUID(int=i))
            b={"answer":"です。｜合成。","sources":[],"text":text,"withdrawn":[]}
            events.append(dict(seq=i,node="pc",op_id=op,id=op,action="chat",counter=0,
                               modified_ms=1800000000000+i,unstable=False,body=b,body_hash=_digest_json(b),
                               request_hash=_digest_json(["chat",{"text":text}])))
            if len(events)==50 or i==4097:self.pair.store.ingest(events);events=[]
        old=None;counts=[]
        while True:
            r=self.search("罗盘刻度",cursor=old)
            counts.append(r.scanned)
            if not r.partial:break
            self.assertFalse(r.hits);old=r.cursor
        self.assertEqual(counts,[2048,2048,1])
        self.assertEqual([h.op_id for h in r.hits],[str(UUID(int=1))])
        self.assertEqual(r.hits[0].origin,"pc")

    def test_page_combines_top_results_and_does_not_copy_raw_history(self):
        self.chat("导轨精度测量最旧。")
        self.chat("无关一")
        self.chat("导轨精度使用记录。")
        with patch.object(m,"_PAGE",1):
            r=self.search("导轨精度测量")
            while r.partial:r=self.search("导轨精度测量",cursor=r.cursor)
            self.assertEqual(len(r.hits),2)
            self.assertIn("最旧",r.hits[0].quote)
            self.assertNotIn("导轨",repr(self.rag._slots))
            self.assertNotIn("使用记录",repr(self.rag._slots))


if __name__=="__main__":unittest.main()
