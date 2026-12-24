"""#195 synthetic local ordinary ledger, real RAG, no model or external requests."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest import mock
from uuid import uuid4

from amadeus.web_memory_agent import MemoryAgentStore
from amadeus.web_provider_service import _Pair


def ident(): return str(uuid4())

def command(action,**fields):
    return json.dumps({"action":action,**fields},ensure_ascii=False)


class ModelMemoryAgentTests(unittest.TestCase):
    def setUp(self):
        self.base=Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.pair=_Pair(self.base/"store.sqlite","cloud")
        self.addCleanup(self.pair.stop)
        self.path=self.base/"memory-agent.sqlite"
        MemoryAgentStore.initialize(self.path,self.pair)
        self.store=MemoryAgentStore(self.path,self.pair)
        self.allow=True
        self.private=False

    def chat(self,text="我平时更喜欢喝无糖绿茶。",answer="そうね。｜这是一句合成助手回复。",refs=None):
        op=ident()
        if refs is None:
            self.pair.state("_computed_chat",("synthetic",{"op_id":op,"text":text},answer))
        else:
            self.pair.state("_computed_chat_with_sources",("synthetic",{"op_id":op,"text":text},answer,refs))
        return op

    def agenda(self,title="纸桥散步",op=None):
        version=ident()
        obj={"op_id":version,"title":title,"date":"2031-05-05"}
        if op: obj["id"]=op
        self.pair.state("agenda",obj)
        return version

    def begin(self,op):
        return self.store.begin(op,allowed=lambda:self.allow,private=lambda:self.private)

    def suggest(self,op,quote="无糖绿茶"):
        return self.begin(op).step(command("remember",category="preference",quote=quote))

    def test_source_bound_suggestion_survives_restart_not_transcript(self):
        op=self.chat()
        baseline=self.pair.store.head()
        res=self.suggest(op)
        self.assertEqual(res["status"],"pending")
        self.assertEqual(self.store.list("approved",allowed=True),[])
        self.store=MemoryAgentStore(self.path,self.pair)
        p,=self.store.list("pending",allowed=True)
        self.assertEqual(p["quote"],"无糖绿茶")
        self.assertEqual(p["source"]["op_id"],op)
        self.assertEqual(p["source"]["origin"],"cloud")
        self.assertEqual(p["category"],"preference")
        row=self.store.review(res["id"],"approve",allowed=True)
        self.assertEqual(row["state"],"approved")
        self.assertEqual(self.store.list("approved",allowed=True),[row])
        self.assertEqual(self.suggest(op)["status"],"already_considered")
        self.assertEqual(self.pair.store.head(),baseline)
        for secret in ("我平时更喜欢","无糖绿茶","合成助手回复"):
            self.assertNotIn(secret.encode(),self.path.read_bytes())

    def test_manual_reject_is_durable_and_cannot_be_model_overridden(self):
        op=self.chat(); item=self.suggest(op)
        i=item["id"]
        self.store.review(i,"approve",allowed=True)
        self.store.review(i,"reject",allowed=True)
        self.store=MemoryAgentStore(self.path,self.pair)
        with self.assertRaisesRegex(ValueError,"rejected_memory_item"):
            self.store.review(i,"approve",allowed=True)
        self.assertEqual(self.suggest(op)["status"],"already_considered")
        self.assertEqual(self.store.list("rejected",allowed=True)[0]["id"],i)
        with self.assertRaises(ValueError):
            self.begin(op).step(command("approve",id=i))

    def test_fabricated_or_other_author_quote_and_arbitrary_tool_rejected(self):
        op=self.chat()
        for raw in (command("remember",category="fact",quote="肯定喜欢咖啡"),
                    command("remember",category="fact",quote="这是一句合成助手回复"),
                    command("remember",category="diagnosis",quote="绿茶"),
                    command("remember",category="fact",quote="绿茶",op_id=op),
                    command("delete",id=op),command("search",query="绿茶",target="private"),
                    '{"action":"search","action":"remember","query":"a"}',
                    command("search",query="x"*65),"[]",command("shell",cmd="whoami")):
            with self.subTest(raw=raw),self.assertRaises(ValueError):
                self.begin(op).step(raw)
        self.assertFalse(self.store.list("pending",allowed=True))

    def test_private_or_revoked_blocks_writes_or_view(self):
        op=self.chat(); turn=self.begin(op)
        self.private=True
        with self.assertRaises(ValueError):
            turn.step(command("remember",category="interest",quote="绿茶"))
        self.private=False
        item=self.suggest(op)
        for flag,lane in ((False,False),(1,False),(True,True),(True,None)):
            for fn in (lambda:self.store.list("pending",allowed=flag,private=lane),
                       lambda:self.store.review(item["id"],"approve",allowed=flag,private=lane)):
                with self.assertRaisesRegex(ValueError,"memory_agent_disabled"): fn()
        self.allow=False
        with self.assertRaisesRegex(ValueError,"memory_agent_disabled"):
            turn.step(command("search",query="绿茶"))
        self.assertEqual(self.store.list("approved",allowed=True),[])

    def test_stale_current_turn_and_deleted_or_rescheduled_dependency(self):
        agenda=self.agenda()
        op=self.chat(refs=((agenda,"cloud",agenda),))
        item=self.suggest(op)
        self.store.review(item["id"],"approve",allowed=True)
        old_turn=self.begin(op)
        self.chat("另一条输入")
        with self.assertRaisesRegex(ValueError,"stale_memory_turn"):
            old_turn.step(command("remember",category="fact",quote="绿茶"))
        with self.assertRaisesRegex(ValueError,"not_current_ordinary_turn"):
            self.begin(op)
        self.agenda("纸桥改期",agenda)
        self.assertFalse(self.store.list("approved",allowed=True))
        with self.assertRaisesRegex(ValueError,"memory_source_unavailable"):
            self.store.review(item["id"],"approve",allowed=True)
        version=self.agenda("测试撤回")
        op=self.chat("喜欢星空",refs=((version,"cloud",version),))
        other=self.suggest(op,"喜欢星空")
        self.pair.state("delete",{"op_id":ident(),"id":version})
        self.assertFalse(self.store.list("pending",allowed=True))
        with self.assertRaises(ValueError):
            self.store.review(other["id"],"reject",allowed=True)

    def test_rag_model_facing_query_has_only_live_agenda_not_older_chats(self):
        aid=self.agenda("纸桥进展分享")
        self.chat("纸桥私有样例标记 only-local-quote")
        op=self.chat("你想查询哪项记忆？")
        result=self.begin(op).step(command("search",query="纸桥"))
        self.assertIn("纸桥进展分享",result["evidence"])
        self.assertNotIn("only-local-quote",str(result))
        self.assertIn([aid,"cloud",aid],result["input_versions"])
        self.assertGreaterEqual(result["local_review_hits"],1)
        self.assertLessEqual(len(result["evidence"]),480)
        self.assertEqual(result["usage"],"ordinary_local_preview_only")
        self.assertFalse(self.store.list("pending",allowed=True))

    def test_bounded_tools_and_no_bulk_or_malformed_json(self):
        op=self.chat()
        t=self.begin(op)
        for _ in range(2):
            r=t.step(command("search",query="无糖"))
            self.assertFalse(r["evidence"])
        with self.assertRaisesRegex(ValueError,"memory_query_limit"):
            t.step(command("search",query="无糖"))
        with self.assertRaisesRegex(ValueError,"memory_round_limit"):
            t.step(command("done"))
        t=self.begin(op)
        self.assertEqual(t.step(command("done")),{"action":"done"})
        with self.assertRaisesRegex(ValueError,"memory_round_limit"):
            t.step(command("done"))
        t=self.begin(op)
        for _ in range(3):
            with self.assertRaises(ValueError):t.step("X"*513)
        with self.assertRaisesRegex(ValueError,"memory_round_limit"):t.step(command("done"))

    def test_source_revision_change_during_search_invalidates_result(self):
        from amadeus.web_memory_rag import LocalMemoryRAG
        aid=self.agenda()
        t=self.begin(self.chat())
        orig=LocalMemoryRAG.search
        def race(rag,*a,**k):
            report=orig(rag,*a,**k)
            self.agenda("纸桥修订",aid)
            return report
        with mock.patch.object(LocalMemoryRAG,"search",race), self.assertRaises(ValueError):
            t.step(command("search",query="纸桥"))

    def test_duplicate_turn_across_workers_cannot_multiply_suggestions(self):
        op=self.chat()
        with ThreadPoolExecutor(2) as ex:
            results=list(ex.map(lambda _:self.suggest(op),range(2)))
        self.assertCountEqual([r["status"] for r in results],["pending","already_considered"])
        self.assertEqual(len(self.store.list("pending",allowed=True)),1)

    def test_identity_rollback_lost_state_and_posix_permissions_fail_closed(self):
        other=_Pair(self.base/"other.sqlite","pc"); self.addCleanup(other.stop)
        with self.assertRaisesRegex(ValueError,"wrong_memory_agent_identity"):
            MemoryAgentStore(self.path,other)
        with self.assertRaisesRegex(ValueError,"memory_agent_store_exists"):
            MemoryAgentStore.initialize(self.path,self.pair)
        op=self.chat()
        self.suggest(op)
        old=self.pair.ledger.current
        self.pair.ledger.current=replace(old,head_floor=self.pair.store.head()+5)
        with self.assertRaises(ValueError):
            self.store.list("pending",allowed=True)
        self.pair.ledger.current=old
        if os.name=="posix":
            os.chmod(self.path,0o644)
            with self.assertRaisesRegex(ValueError,"unsafe_memory_agent_store"):
                MemoryAgentStore(self.path,self.pair)
            os.chmod(self.path,0o600)
        self.path.unlink()
        with self.assertRaises((OSError,ValueError)):
            self.store.list("pending",allowed=True)
        self.assertFalse(self.path.exists())


if __name__=="__main__":
    unittest.main()

