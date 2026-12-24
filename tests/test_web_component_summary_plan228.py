from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from uuid import uuid4
from amadeus.web_memory_component_store import ComponentStore
from amadeus.web_component_summary_plan import ComponentSummaryPlanner
from amadeus.web_memory_window import TokenBudget
import json


class SummaryPlan(TestCase):
    def setUp(self):
        p=Path(self.enterContext(TemporaryDirectory())).resolve()
        self.store=ComponentStore.initialize(p/"db",p/"floor",pair=str(uuid4()),node="cloud")
        self.addCleanup(self.store.close)
        self.u,self.a=self.store.append_turn(str(uuid4()),"我们先解决接口超时，再测音频。","はい。｜我会核对日志。",context=self.store.freeze((),mode="normal"),mode="normal")
        self.p=ComponentSummaryPlanner(self.store)
        self.budget=TokenBudget("local-test",context_limit=4096)
        self.allowed=True
    def prepare(self,refs=None,**kw):
        return self.p.prepare((self.u,self.a) if refs is None else refs,stream="web",budget=self.budget,allowed=lambda:self.allowed,**kw)
    def finish(self,job,items):
        return self.p.finish(job,{"items":items},allowed=lambda:self.allowed)
    def test_natural_utterance_extract_and_native_withdrawal(self):
        job=self.prepare()
        msg=self.p.model_input(job,allowed=lambda:self.allowed)
        rows=json.loads(msg[-1]["content"])
        self.assertEqual([r["role"] for r in rows],["user","assistant"])
        self.assertNotIn(self.u.operation,msg[-1]["content"])
        ref=self.finish(job,[{"slot":0,"category":"decision","quote":"先解决接口超时"},{"slot":1,"category":"next_step","quote":"我会核对日志"}])
        report=self.p.render(ref,allowed=True)
        self.assertEqual([l["role"] for l in report["lines"]],["user","assistant"])
        self.assertEqual(report["lines"][1]["quote"],"我会核对日志。")
        self.assertEqual(set(report["refs"]),{ref,self.u,self.a})
        self.assertNotIn("先解决接口超时",self.store.read(ref,mode="normal"))
        # Revoking original source automatically invalidates summary and any dependent reply.
        child,answer=self.store.append_turn(str(uuid4()),"接着做什么？","はい。｜继续。",context=self.store.freeze(report["refs"],mode="normal"),mode="normal")
        self.store.withdraw(str(uuid4()),"turn",self.u.operation,mode="normal")
        self.assertEqual(self.store.status(ref,mode="normal"),"invalid")
        self.assertEqual(self.store.status(answer,mode="normal"),"invalid")
        self.assertEqual(self.store.status(child,mode="normal"),"eligible")
    def test_invented_quote_and_replay_refused(self):
        j=self.prepare();self.p.model_input(j,allowed=True)
        with self.assertRaisesRegex(ValueError,"quote_not_exact"):
            self.finish(j,[{"slot":0,"category":"decision","quote":"音频已经修复"}])
        with self.assertRaisesRegex(ValueError,"stale_summary_plan"):self.finish(j,[])
    def test_cancelled_lane_or_source_revision_refused(self):
        j=self.prepare();self.allowed=False
        with self.assertRaises(ValueError):self.p.model_input(j,allowed=lambda:self.allowed)
        self.allowed=True;self.store.withdraw(str(uuid4()),"user",self.u.operation,mode="normal")
        with self.assertRaisesRegex(ValueError,"stale_summary_source"):self.finish(j,[])
    def test_no_cloud_private_duplicate_or_invalid_fields(self):
        with self.assertRaises(ValueError):self.prepare(route="cloud")
        with self.assertRaises(ValueError):self.prepare(private=True)
        j=self.prepare();self.p.model_input(j,allowed=True)
        with self.assertRaises(ValueError):
            self.finish(j,[{"slot":0,"category":"decision","quote":"先解决接口超时","op":"fake"}])
        j=self.prepare();self.p.model_input(j,allowed=True);self.assertIsNone(self.finish(j,[]))
    def test_disable_clears_pending_ticket(self):
        j=self.prepare();self.p.clear()
        with self.assertRaisesRegex(ValueError,"stale_summary_plan"):
            self.p.model_input(j,allowed=True)
    def test_budget_does_not_truncate_source_body(self):
        l,_=self.store.append_turn(str(uuid4()),"长"*1900,"はい。｜合成。",context=self.store.freeze((),mode="normal"),mode="normal")
        job=self.prepare(refs=(l,self.u))
        self.assertTrue(job.partial)
        rows=json.loads(self.p.model_input(job,allowed=True)[-1]["content"])
        self.assertEqual(len(rows),1)
        self.assertEqual(rows[0]["text"],"我们先解决接口超时，再测音频。")

    def test_plan_proves_actual_departed_window_and_two_native_receipts(self):
        from amadeus.web_component_lifetime import ComponentLifetime
        life=ComponentLifetime(self.store)
        u2,a2=self.store.append_turn(str(uuid4()),"续接。","はい。｜继续。",context=self.store.freeze((self.u,self.a),mode="normal"),mode="normal")
        life.observe_window(((self.u,self.a),),committed_user=u2,committed_answer=a2,stream="web",allowed=True)
        u3,a3=self.store.append_turn(str(uuid4()),"新话题。","はい。｜新的话题。",context=self.store.freeze((),mode="normal"),mode="normal")
        life.observe_window((),committed_user=u3,committed_answer=a3,stream="web",allowed=True)
        plan=self.p.prepare_departures(life,a3,stream="web",budget=self.budget,allowed=True)
        self.assertIsNotNone(plan)
        self.p.model_input(plan,allowed=True)
        ref=self.finish(plan,[{"slot":0,"category":"decision","quote":"先解决接口超时"}])
        report=self.p.render(ref,allowed=True)
        self.assertTrue(report["actual_departure"])
        self.assertEqual(len(report["refs"]),4) # summary, original and both exact receipts
        self.store.withdraw(str(uuid4()),"assistant",a3.operation,mode="normal")
        self.assertEqual(self.store.status(ref,mode="normal"),"invalid")
    def test_extract_cannot_drop_negation_or_repeat_dispatch(self):
        user,_=self.store.append_turn(str(uuid4()),"我不同意先修改这个设置。","はい。｜了解。",context=self.store.freeze((),mode="normal"),mode="normal")
        j=self.prepare(refs=(user,))
        with self.assertRaisesRegex(ValueError,"summary_input_not_taken"):
            self.finish(j,[])
        j=self.prepare(refs=(user,));self.p.model_input(j,allowed=True)
        with self.assertRaisesRegex(ValueError,"already_taken"):
            self.p.model_input(j,allowed=True)
        ref=self.finish(j,[{"slot":0,"category":"decision","quote":"同意先修改"}])
        report=self.p.render(ref,allowed=True)
        self.assertEqual(report["lines"][0]["quote"],"我不同意先修改这个设置。")
    def test_render_refuses_truncated_negation_even_with_valid_raw_parent(self):
        from uuid import UUID,uuid5
        from amadeus.web_component_summary_plan import SCHEMA,_json
        u,_=self.store.append_turn(str(uuid4()),"我不同意这个方案。","はい。｜了解。",context=self.store.freeze((),mode="normal"),mode="normal")
        o={"schema":SCHEMA,"stream":"web","parts":[{"source":u.wire(),"category":"decision","start":2,"count":6}],"windows":[]}
        forged=self.store.append_derived("summary",str(uuid5(UUID(self.store.pair),_json(o))),_json(o),context=self.store.freeze((u,),mode="normal"),mode="normal")
        with self.assertRaises(ValueError):self.p.render(forged,allowed=True)