"""No local model or remote provider is started: trusted executor with synthetic methods."""
from threading import Event, Thread
from unittest import TestCase
from uuid import uuid4
from amadeus.web_amf2_planner import AMF2LocalPlanner
from amadeus.web_memory_plan import empty
from amadeus.web_pc_bridge import LocalPCExecutor


class Executor(LocalPCExecutor):
    def __init__(self):
        self.online=True;self.name="synthetic-pc";self.calls=[]
        self.raw={"queries":["纸桥"],"remember":{"category":"preference","quote":"我喜欢纸桥"}}
        self.dispatch=None;self.cap=True
    def catalog(self):
        return {"online":self.online,"node_name":self.name,"memory_plan_ready":self.cap,
                "llm_models":["gemma-local"], "memory_plan_models":["gemma-local"] if self.cap else []}
    def run_memory_plan(self,model,prompt,cancel):
        self.calls.append((model,prompt))
        if self.dispatch:self.dispatch()
        return self.raw


class PlannerTests(TestCase):
    def setUp(self):
        self.e=Executor();self.t=600;self.allowed=True
        self.p=AMF2LocalPlanner(self.e,"gemma-local",enabled=True,clock=lambda:self.t)
        self.cancel=Event()
    def run_plan(self,op=None,prompt="我喜欢纸桥"):
        return self.p.plan(prompt,self.cancel,allowed=lambda:self.allowed,op_id=op or str(uuid4()))
    def test_current_only_and_idempotent(self):
        op=str(uuid4())
        self.assertEqual(self.run_plan(op),self.e.raw)
        self.assertEqual(self.e.calls,[("gemma-local","我喜欢纸桥")])
        self.assertEqual(self.run_plan(op),empty())
        self.assertEqual(len(self.e.calls),1)
    def test_disabled_or_denied_does_not_dispatch(self):
        self.p.configure(False)
        self.assertEqual(self.run_plan(),empty())
        self.p.configure(True);self.allowed=False
        self.assertEqual(self.run_plan(),empty())
        self.assertFalse(self.e.calls)
    def test_old_bridge_and_malformed_response(self):
        self.e.cap=False;self.assertEqual(self.run_plan(),empty());self.assertFalse(self.e.calls)
        self.e.cap=True
        self.e.raw={"queries":["纸桥"],"remember":{"category":"fact","quote":"模型编造"}}
        self.assertEqual(self.run_plan(),empty())
    def test_route_revocation_cancel_discard(self):
        self.e.dispatch=lambda:setattr(self.e,"name","other")
        self.assertEqual(self.run_plan(),empty())
        self.e.dispatch=lambda:setattr(self,"allowed",False)
        self.assertEqual(self.run_plan(),empty())
        self.allowed=True;self.e.dispatch=self.cancel.set
        self.assertEqual(self.run_plan(),empty())
    def test_clear_and_busy_do_not_redispatch_same_op(self):
        entered,release=Event(),Event()
        self.e.dispatch=lambda:(entered.set(),release.wait(3))
        outputs=[];x=Thread(target=lambda:outputs.append(self.run_plan()))
        x.start()
        try:
            self.assertTrue(entered.wait(1))
            other=str(uuid4())
            self.assertEqual(self.run_plan(other),empty())
            self.p.clear()
        finally:
            release.set();x.join(3)
        self.assertEqual(outputs,[empty()])
        self.assertEqual(self.run_plan(other),empty())
        self.assertEqual(len(self.e.calls),1)
    def test_timeout_late_result(self):
        self.e.dispatch=lambda:setattr(self,"t",781)
        self.assertEqual(self.run_plan(),empty())

    def test_nonempty_lease_rechecks_route_and_epoch(self):
        op=str(uuid4())
        self.assertEqual(self.run_plan(op),self.e.raw)
        def valid():return self.p.valid_plan(op,allowed=lambda:self.allowed,cancel=self.cancel)
        self.assertTrue(valid())
        self.e.name="other";self.assertFalse(valid())
        self.e.name="synthetic-pc";self.assertTrue(valid())
        self.p.configure(False);self.p.configure(True);self.assertFalse(valid())
        self.assertEqual(self.run_plan(op),empty())
        self.assertEqual(len(self.e.calls),1)
    def test_empty_or_expired_has_no_lease(self):
        self.e.raw=empty();op=str(uuid4())
        self.assertEqual(self.run_plan(op),empty())
        self.assertFalse(self.p.valid_plan(op,allowed=lambda:True,cancel=self.cancel))
        self.e.raw={"queries":["纸桥"],"remember":None};op=str(uuid4())
        self.assertTrue(self.run_plan(op)["queries"])
        self.t+=181
        self.assertFalse(self.p.valid_plan(op,allowed=lambda:True,cancel=self.cancel))