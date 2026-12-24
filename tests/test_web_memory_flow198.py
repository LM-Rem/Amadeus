"""Synthetic real AMF1/RAG/proposal-chain checks; never initializes Ollama or a provider."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from threading import Event
import tempfile
import time
import unittest
from uuid import uuid4

from amadeus.web_memory_agent import MemoryAgentStore
from amadeus.web_memory_flow import LocalMemoryFlow
from amadeus.web_provider_service import _Pair


def uid():return str(uuid4())


class Flow198(unittest.TestCase):
    def setUp(self):
        self.base=Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.pair=_Pair(self.base/"cloud.sqlite","cloud");self.addCleanup(self.pair.stop)
        path=self.base/"proposals.sqlite"
        MemoryAgentStore.initialize(path,self.pair)
        self.store=MemoryAgentStore(path,self.pair)
        self.clock=1000.
        self.permission=True
        self.private=False
        self.ev=Event()
        self.prompt="以后给我推荐无糖绿茶。"
        self.model="fixture-local:12b"
        self.cfg={"llm":{"provider":"pc_local","model":self.model}}
        self.catalog={"online":True,"memory_plan_ready":True,"llm_models":[self.model],
                      "memory_plan_models":[self.model],"node_name":"synthetic-node"}
        self.calls=[]
        self.reply={"queries":["纸桥"],"remember":{"category":"preference","quote":"无糖绿茶"}}
        self.during=lambda:None
        def run(model,prompt,cancel):
            self.calls.append((model,prompt,cancel));self.during()
            return self.reply
        self.bridge=SimpleNamespace(catalog=lambda:self.catalog.copy(),run_memory_plan=run)
        self.server=SimpleNamespace(pc_bridge=self.bridge,live_settings=SimpleNamespace(get=lambda:self.cfg))
        self.flow=LocalMemoryFlow(self.server,self.store,enabled=True,clock=lambda:self.clock)
        self.session=uid()

    def args(self,session=None):
        return dict(allowed=lambda:self.permission,private=lambda:self.private,session=session or self.session)

    def ask(self,session=None):
        return self.flow.prepare(self.prompt,self.ev,**self.args(session))

    def evidence(self,plan,session=None,**kw):
        args=dict(prompt=self.prompt,cancel_event=self.ev,**self.args(session))
        args.update(kw)
        return self.flow.evidence(plan,**args)

    def done(self,plan,op,session=None,**kw):
        args=dict(prompt=self.prompt,cancel_event=self.ev,**self.args(session))
        args.update(kw)
        return self.flow.finalize(plan,op,**args)

    def chat(self,text=None):
        op=uid()
        self.pair.state("_computed_chat",("synthetic",{"text":text or self.prompt,"op_id":op},"はい。｜好的。"))
        return op

    def agenda(self,subject=None):
        op=uid()
        req={"title":"纸桥实验","date":"2031-01-03" if subject else "2031-01-02","op_id":op}
        if subject:req["id"]=subject
        self.pair.state("agenda",req)
        return op

    def test_real_rag_to_bound_proposal_only_after_successful_local_commit(self):
        self.chat("纸桥旧消息：human_review_marker")
        a=self.agenda()
        plan=self.ask()
        self.assertIsNotNone(plan)
        self.assertEqual(self.calls,[(self.model,self.prompt,self.ev)])
        e=self.evidence(plan)
        self.assertIn("纸桥实验",e.text)
        self.assertNotIn("human_review_marker",e.text)
        self.assertLessEqual(e.chars,640);self.assertLessEqual(e.utf8_bytes,1600)
        self.assertEqual(e.input_versions,((a,"cloud",a),))
        self.assertFalse(self.store.list("pending",allowed=True))
        op=self.chat()
        baseline=self.pair.store.head()
        result=self.done(plan,op)
        self.assertEqual(result["status"],"pending")
        p,=self.store.list("pending",allowed=True)
        self.assertEqual((p["quote"],p["source"]["op_id"]),("无糖绿茶",op))
        self.assertFalse(self.store.list("approved",allowed=True))
        self.assertEqual(self.pair.store.head(),baseline)
        self.assertIsNone(self.done(plan,op))
        self.assertEqual(len(self.calls),1)

    def test_disabled_private_old_or_nonlocal_catalog_cannot_call(self):
        flow=LocalMemoryFlow(self.server,self.store)
        self.assertIsNone(flow.prepare(self.prompt,self.ev,**self.args()))
        self.permission=False
        self.assertIsNone(self.ask());self.permission=True
        self.private=True
        self.assertIsNone(self.ask());self.private=False
        base=self.catalog.copy()
        for field,val in (("online",False),("online",1),("memory_plan_ready",False),
                          ("memory_plan_models",[]),("memory_plan_models",None),("llm_models",[])):
            self.catalog=dict(base,**{field:val})
            self.assertIsNone(self.ask())
        self.catalog=base
        self.cfg["llm"]["provider"]="server_default"
        self.assertIsNone(self.ask())
        self.cfg["llm"].update(provider="pc_local",model="fixture-cloud")
        self.assertIsNone(self.ask())
        self.cfg["llm"]["model"]=self.model
        self.ev.set()
        self.assertIsNone(self.ask())
        self.assertFalse(self.calls)

    def test_unsafe_plan_no_refine_or_fallback(self):
        self.agenda()
        malicious=({"queries":["a","b","c"],"remember":None},
                   {"queries":["a"*65],"remember":None},
                   {"queries":[],"remember":{"quote":"不存在的话","category":"fact"}},
                   {"queries":[],"remember":{"quote":"无糖","category":"fact","external":"https://fixture"}},
                   {"queries":["纸桥"],"remember":None,"execute":"shell"},
                   {"queries":["https://fixture.invalid"],"remember":None},
                   {"queries":[],"remember":None})
        for i,plan in enumerate(malicious):
            self.reply=plan
            session=str(i)
            self.assertIsNone(self.ask(session))
            self.assertIsNone(self.ask(session))
        self.assertEqual(len(self.calls),len(malicious))
        self.assertFalse(self.store.list("pending",allowed=True))

    def test_planner_failure_or_offline_during_request_silent_no_retry(self):
        self.during=lambda: self.catalog.update(online=False)
        self.assertIsNone(self.ask())
        self.catalog["online"]=True
        self.assertIsNone(self.ask())
        def fail(): raise TimeoutError("synthetic")
        self.during=fail
        self.assertIsNone(self.ask("fresh"))
        self.assertIsNone(self.ask("fresh"))
        self.assertEqual(len(self.calls),2)

    def test_temporal_and_prompt_binding_cannot_confirm_an_old_or_wrong_turn(self):
        old=self.chat()
        plan=self.ask()
        self.assertIsNone(self.done(plan,old))
        plan=self.ask("job2")
        other=self.chat("另一项输入也有无糖绿茶")
        self.assertIsNone(self.done(plan,other,"job2"))
        plan=self.ask("job3")
        good=self.chat()
        self.assertIsNone(self.done(plan,good,"another-job"))
        self.assertIsNone(self.done(plan,good,"job3",prompt="伪造无糖绿茶"))
        self.assertIsNone(self.done(plan,good,"job3",cancel_event=Event()))
        self.assertEqual(self.done(plan,good,"job3")["status"],"pending")

    def test_invalidation_refuses_evidence_and_finalization(self):
        a=self.agenda()
        p=self.ask()
        self.agenda(a)
        self.assertIsNone(self.evidence(p))
        p=self.ask("rev")
        self.catalog["node_name"]="different"
        self.assertIsNone(self.evidence(p,"rev"))
        op=self.chat()
        self.assertIsNone(self.done(p,op,"rev"))
        p=self.ask("clear")
        self.flow.clear()
        self.assertIsNone(self.evidence(p,"clear"))
        op=self.chat()
        self.assertIsNone(self.done(p,op,"clear"))
        p=self.ask("expired")
        self.clock+=181
        self.assertIsNone(self.evidence(p,"expired"))
        self.assertIsNone(self.done(p,self.chat(),"expired"))
        self.assertFalse(self.store.list("pending",allowed=True))

    def test_original_grant_stays_required_across_callbacks(self):
        a=self.agenda()
        p=self.ask()
        self.permission=False
        self.assertIsNone(self.evidence(p,allowed=True))
        self.assertIsNone(self.done(p,self.chat(),allowed=True))
        self.permission=True
        p=self.ask("private")
        self.private=True
        self.assertIsNone(self.evidence(p,"private",private=False))
        self.assertIsNone(self.done(p,self.chat(),"private",private=False))
        self.assertFalse(self.store.list("pending",allowed=True))

    def test_busy_concurrency_returns_without_wait_and_clear_cancels_running_result(self):
        entered,release=Event(),Event()
        def block():
            entered.set();release.wait(3)
        self.during=block
        with ThreadPoolExecutor(2) as pool:
            original=pool.submit(self.ask)
            try:
                self.assertTrue(entered.wait(2))
                start=time.monotonic()
                self.assertIsNone(self.ask())
                self.assertIsNone(self.ask("another-job"))
                self.assertLess(time.monotonic()-start,1.)
                self.flow.clear()
            finally:release.set()
            self.assertIsNone(original.result(timeout=2))
        self.assertEqual(len(self.calls),1)
        self.assertFalse(self.store.list("pending",allowed=True))

    def test_bounded_slot_pressure_and_oversized_prompt(self):
        self.assertIsNone(self.flow.prepare("x"*2001,self.ev,**self.args()))
        self.reply={"queries":[],"remember":{"category":"interest","quote":"无糖绿茶"}}
        answers=[self.ask("job-"+str(i)) for i in range(80)]
        self.assertEqual(sum(p is not None for p in answers),64)
        self.assertEqual(len(self.calls),64)
        self.clock+=181
        self.assertIsNotNone(self.ask("new-slot"))
        self.assertIsNone(self.evidence(answers[0],"job-0"))
        self.assertFalse(self.store.list("pending",allowed=True))

    def test_rollback_and_search_only_no_write(self):
        self.reply={"queries":["纸桥"],"remember":None}
        self.agenda()
        p=self.ask()
        self.assertIsNotNone(self.evidence(p))
        self.assertIsNone(self.done(p,self.chat()))
        self.assertFalse(self.store.list("pending",allowed=True))
        self.pair.ledger.current=replace(self.pair.ledger.current,head_floor=self.pair.store.head()+10)
        self.assertIsNone(self.ask("bad-rollback"))
        self.assertEqual(len(self.calls),1)


if __name__=="__main__":
    unittest.main()

