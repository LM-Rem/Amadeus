"""Actual s5 window departures + one bounded same-resident extractive planner."""
from contextlib import contextmanager,nullcontext
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from unittest import TestCase
from unittest.mock import patch
from uuid import uuid4

from amadeus.web_amf2_runtime import LocalAccess,LoopbackModel
from amadeus.web_component_evidence_reply import ComponentEvidenceReply
from amadeus.web_component_lifetime import ComponentLifetime
from amadeus.web_component_summary_orchestration import ComponentSummaryOrchestrator,resident_summary_planners,recent_summary_refs
from amadeus.web_component_summary_plan import ComponentSummaryPlanner,SYSTEM
from amadeus.web_memory_component_store import ComponentStore
from tests import test_pc_offline_dialogue as fakepc

TEXT="这批记录先核对波形，然后再看接口。"
REPLY={"ja":"わかった。","zh":"知道了。","face":"neutral","motion":"none"}
def uid():return str(uuid4())


class Compression(TestCase):
    def setUp(self):
        p=Path(self.enterContext(TemporaryDirectory())).resolve()
        self.s=ComponentStore.initialize(p/"db",p/"floor",pair=uid(),node="pc")
        self.addCleanup(self.s.close)
        self.life=ComponentLifetime(self.s)
        self.local=LoopbackModel(fakepc.MODEL)
        self.tick=100.
        self.auth=True
        self.guards=0
        self.server,_,_=self.enterContext(fakepc.fake(weights=True))
        self.call=self.local._backend._call
        self.hook=None
        self.plan_rows=[]
        self.output=None
        self.enterContext(patch.object(self.local._backend,"_call",side_effect=self.dispatch))

    @contextmanager
    def guard(self):
        if not self.auth:raise ValueError("session_revoked")
        self.guards+=1
        try:yield
        finally:self.guards-=1

    def dispatch(self,path,data,*,cancel=None):
        if path=="/api/chat":
            if data["messages"][0]["content"]==SYSTEM:
                self.assertEqual(self.guards,0) # no host gate across inference
                self.assertFalse(self.s._lock._is_owned())
                self.assertEqual(data["options"],{"num_ctx":4096,"num_predict":256})
                self.assertEqual(len(data["messages"]),2)
                rows=json.loads(data["messages"][1]["content"])
                self.assertTrue(all(set(r)=={"slot","role","text"} for r in rows))
                self.assertTrue(all(r["role"] in ("user","assistant") for r in rows))
                self.plan_rows.append(rows)
                chosen=next((r for r in rows if TEXT in r["text"]),None)
                result={"items":[{"slot":chosen["slot"],"category":"next_step","quote":"先核对波形"}]} if chosen else {"items":[]}
                self.server.model_reply=self.output if self.output is not None else result
                v=self.call(path,data,cancel=cancel)
                if self.hook:self.hook()
                return v
            self.server.model_reply=REPLY
        return self.call(path,data,cancel=cancel)

    def setup_runtime(self,enabled=True):
        self.o=ComponentSummaryOrchestrator(self.s,self.local,clock=lambda:self.tick) if enabled else None
        self.r=ComponentEvidenceReply(self.s,self.local,enabled=True,lifetime=self.life,summary_orchestrator=self.o)
        self.access=LocalAccess("pc",self.guard)

    def seed(self,text):
        return self.s.append_turn(uid(),text,"わかった。｜知道了。",context=self.s.freeze((),mode="normal"),mode="normal")

    def ask(self,text,**kw):
        self.tick+=20.
        return self.r.generate(self.access,op_id=uid(),prompt=text,**kw)

    def depart(self,cancel=None):
        pair=self.seed(TEXT)
        first=self.ask("现在继续协作核对。",recent=[pair])
        self.assertEqual(first["summaryState"],"no_departure")
        self.assertEqual(self.plan_rows,[])
        out=self.ask("还有新的事项等我处理。",recent=[],cancel=cancel)
        return pair,out

    def test_disabled_and_default_no_secondary_model(self):
        self.assertEqual(resident_summary_planners(self.s,[self.local]),{})
        self.setup_runtime(False)
        pair=self.seed(TEXT)
        self.ask("现在继续协作核对。",recent=[pair])
        out=self.ask("还有新的事项等我处理。",recent=[])
        self.assertEqual(out["summaryState"],"off")
        self.assertEqual(self.plan_rows,[])
        self.assertEqual(len(self.server.calls),2)
        self.assertEqual(recent_summary_refs(self.s,self.life,stream="pc",allowed=True),())

    def test_actual_departure_auto_admission_role_proof_and_revocation(self):
        self.setup_runtime();pair,out=self.depart()
        self.assertEqual(out["summaryState"],"saved")
        ref=out["summaryCreated"];self.assertEqual(len(self.plan_rows),1)
        self.assertEqual([r["text"] for r in self.plan_rows[0]],[TEXT,"わかった。｜知道了。"])
        packet=ComponentSummaryPlanner(self.s).render(ref,allowed=True)
        self.assertTrue(packet["actual_departure"])
        self.assertEqual(packet["lines"][0]["quote"],TEXT)
        self.assertEqual(packet["lines"][0]["role"],"user")
        self.assertNotIn(TEXT,self.s.read(ref,mode="normal"))
        self.assertEqual(recent_summary_refs(self.s,self.life,stream="web",allowed=True),())
        self.assertEqual(recent_summary_refs(self.s,self.life,stream="pc",allowed=True),(ref,))
        follow=self.ask("我们继续这一项工作。",recent=[])
        self.assertIn("extract",follow["groups"])
        self.assertIn(ref,self.s.describe(follow["answer"],mode="normal").parents)
        self.assertIn(TEXT,self.server.calls[-1]["messages"][0]["content"])
        quiet=self.ask("こんにちは！",recent=[])
        self.assertNotIn("extract",quiet["groups"]);self.assertEqual(len(self.plan_rows),1)
        self.s.withdraw(uid(),"turn",pair[0].operation,mode="normal")
        self.assertEqual(self.s.status(ref,mode="normal"),"invalid")
        self.assertEqual(self.s.status(follow["answer"],mode="normal"),"invalid")
        self.assertEqual(recent_summary_refs(self.s,self.life,stream="pc",allowed=True),())

    def test_natural_dynamic_short_window_rolls_over_without_special_keyword(self):
        self.setup_runtime()
        # Normally selected recent turns, no trusted explicit Ref/window argument.
        # Distinct ordinary content without "决定："/"下一步：" prefixes.
        source=self.ask(TEXT+"x"*380)
        self.ask("我们之后逐项核对仪表和结果。"+"y"*420)
        saved=[]
        for n in range(8):
            out=self.ask("此时另有一项正在处理的普通合成内容"+str(n)+"z"*520)
            if out["summaryState"]=="saved":saved.append(out["summaryCreated"])
            if saved:break
        self.assertTrue(saved,[(len(x),[r["text"][:30] for r in x]) for x in self.plan_rows])
        packet=ComponentSummaryPlanner(self.s).render(saved[0],allowed=True)
        self.assertIn(source["user"],packet["refs"])
        self.assertEqual(packet["lines"][0]["quote"],TEXT)
        # No model-produced freeform summary nor summary-of-summary as input.
        self.assertNotIn("amadeus-extractive-summary-v1",str(self.plan_rows))

    def test_invalid_output_stale_revision_weights_and_cancel_keep_main_reply(self):
        # Each subcase advances genuine adjacent windows using independent stores.
        cases=("invent","revision","weight","cancel","revoke")
        for case in cases:
            with self.subTest(case=case):
                self.setup_runtime();self.auth=True;self.server.digest="a"*64
                self.output={"items":[{"slot":0,"category":"fact","quote":"假的结果"}]} if case=="invent" else None
                stop=Event()
                def mutate():
                    if case=="revision":self.seed("本轮并发追加的无关源。")
                    if case=="weight":self.server.digest="b"*64
                    if case=="cancel":stop.set()
                    if case=="revoke":self.auth=False
                self.hook=mutate
                before=len(self.plan_rows)
                pair=self.seed(TEXT)
                self.ask("先把现有资料放在近期。",recent=[pair])
                self.output={"items":[{"slot":0,"category":"fact","quote":"假的结果"}]} if case=="invent" else None
                out=self.ask("现在转向另一项任务。",recent=[],cancel=stop)
                self.assertIsNone(out["summaryCreated"],case)
                self.assertNotEqual(out["summaryState"],"saved")
                self.assertEqual(self.s.status(out["answer"],mode="normal"),"eligible")
                self.assertGreaterEqual(len(self.plan_rows),before+1)
                self.auth=True;self.hook=None;self.output=None
                self.server.digest="a"*64

    def test_factory_rejects_wrong_backend_and_wrong_stream(self):
        class Foreign(LoopbackModel):pass
        with self.assertRaisesRegex(ValueError,"direct_resident_planner_only"):
            resident_summary_planners(self.s,[Foreign(fakepc.MODEL)],enabled_models=(fakepc.MODEL,))
        with self.assertRaisesRegex(ValueError,"invalid_resident_summary_models"):
            resident_summary_planners(self.s,[self.local],enabled_models=("unknown",))
        self.setup_runtime();pair,out=self.depart()
        n=len(self.plan_rows)
        with self.assertRaisesRegex(ValueError,"ordinary_component_local_only"):
            self.r.generate(LocalAccess("pc",nullcontext,mode="private"),op_id=uid(),prompt="不保存。")
        self.assertEqual(len(self.plan_rows),n)
        self.assertEqual(self.o.after_commit(self.life,out["answer"],stream="pc",weights="a"*64,guard=self.guard,
                                          allowed=lambda:True,cancel=Event(),private=True),("unavailable",None))

    def test_trusted_model_config_default_off_and_fixture_rejects_actual_setting(self):
        from amadeus.web_component_daily import Daily
        from amadeus.web_component_persistent_host import persistent_host
        other=LoopbackModel("synthetic-other")
        daily=Daily(self.s,None,models=[self.local,other],memory_summary_models=(self.local.model,))
        self.addCleanup(daily.clear)
        self.assertIsNotNone(daily.runs[self.local.model].summary_orchestrator)
        self.assertIsNone(daily.runs[other.model].summary_orchestrator)
        self.assertTrue(daily.settings([self.local.model])["memory_summary"]["enabled"])
        self.assertIn("12",daily.settings([self.local.model])["memory_summary"]["note"])
        with self.assertRaisesRegex(ValueError,"invalid_resident_summary_models"):
            Daily(self.s,None,models=[self.local],memory_summary_models=("not-selected",))
        with self.assertRaisesRegex(ValueError,"explicit_component_start_required"):
            with persistent_host(None,"synthetic-long-password",allow_start=True,synthetic_fixture=True,
                                 memory_summary_models=(self.local.model,)):
                self.fail("synthetic persistent must not use actual resident compression")
