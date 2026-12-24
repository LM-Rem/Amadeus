"""Actual trusted s5 runtime capacity checks at dispatch, commit, and optional effects."""
from contextlib import ExitStack,nullcontext
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
import unittest
from unittest.mock import patch
from uuid import uuid4

from amadeus import web_memory_component_store as native
from amadeus.web_amf2_planner import AMF2LocalPlanner
from amadeus.web_amf2_runtime import LocalAccess
from amadeus.web_component_capacity_gate import ComponentCapacityGate,ComponentCapacityBlocked
from amadeus.web_component_evidence_reply import ComponentEvidenceReply
from amadeus.web_component_lifetime import ComponentLifetime
from amadeus.web_pc_bridge import LocalPCExecutor
from amadeus.web_memory_window import TokenBudget
from tests.test_web_component_current_cloud239 import TestCloud239 as CloudFixture
from tests.test_web_component_qq_dialogue235 import QQNative235 as QQFixture
from tests.test_web_component_qq_proactive230 import TestComponentQQ230 as ProactiveFixture
from tests.test_web_component_summary_plan228 import SummaryPlan as SummaryFixture


MODE="normal"
MODEL="synthetic-capacity-gate"
ACK="そうね。｜好的。"
def uid():return str(uuid4())


class Probe:
    model=MODEL
    def __init__(self):self.ready_count=0;self.calls=0;self.hook=None
    def ready(self):self.ready_count+=1;return True
    def generate(self,ctx,prompt,cancel):
        self.calls+=1
        if self.hook:self.hook()
        return ACK


class Planner(LocalPCExecutor):
    def __init__(self):self.calls=0
    def catalog(self):
        return {"online":True,"node_name":"capacity-fixture","memory_plan_ready":True,
                "llm_models":[MODEL],"memory_plan_models":[MODEL]}
    def run_memory_plan(self,*a,**kw):
        self.calls+=1
        return {"queries":[],"remember":None}


class RuntimeGate(unittest.TestCase):
    def setUp(self):
        stack=self.enterContext(ExitStack());root=Path(stack.enter_context(TemporaryDirectory(prefix="amadeus-capacity243-"))).resolve()
        self.s=native.ComponentStore.initialize(root/"native.db",root/"floor.db",pair=uid(),node="pc")
        stack.callback(self.s.close)
        self.probe=Probe();self.access=LocalAccess("pc",nullcontext)
        self.clock=0
    def append(self,n=0):
        return self.s.append_turn(uid(),f"合成输入{n}。",ACK,context=self.s.freeze([],mode=MODE),mode=MODE)
    def runtime(self,*,lifetime=None,planner=None):
        return ComponentEvidenceReply(self.s,self.probe,enabled=True,budget=TokenBudget(),
                                      lifetime=lifetime,planner=planner)
    def test_event_headroom_denial_before_any_main_or_planning_dispatch(self):
        with patch.object(native,"MAX_EVENTS",12),patch.object(native,"MAX_NODES",12):
            root=self.append()[0]
            for i in range(3):self.append(i)
            # events 8, ordinary limit 9, next pair costs 2; no paid or local model call.
            planner=Planner();r=self.runtime(planner=AMF2LocalPlanner(planner,MODEL,enabled=True))
            with self.assertRaisesRegex(ComponentCapacityBlocked,"component_ordinary_capacity_reserved"):
                r.generate(self.access,op_id=uid(),prompt="合成模型不应调用。")
            self.assertEqual((self.probe.ready_count,self.probe.calls,planner.calls),(0,0,0))
            self.assertFalse(r.capacity.status(allowed=True)["ordinaryAllowed"])
            self.s.withdraw(uid(),"turn",root.operation,mode=MODE)
            self.assertEqual(self.s.stats(mode=MODE)["events"],9)
            self.assertEqual(self.s.status(root,mode=MODE),"invalid")

    def test_edge_near_full_preflight_even_before_context_or_planner(self):
        with patch.object(native,"MAX_EDGES",33):
            self.append();self.append()
            r=self.runtime();q=uid()
            with self.assertRaises(ComponentCapacityBlocked):r.generate(self.access,op_id=q,prompt="合成边预算。")
            self.assertEqual(self.probe.calls,0)
            self.assertEqual(self.s.stats(mode=MODE)["edges"],2)

    def test_capacity_change_after_one_generation_rejects_commit_without_replay(self):
        with patch.object(native,"MAX_EVENTS",20),patch.object(native,"MAX_NODES",20):
            for i in range(6):self.append(i)
            r=self.runtime();op=uid()
            self.probe.hook=lambda:self.append(999)
            with self.assertRaises(ComponentCapacityBlocked):r.generate(self.access,op_id=op,prompt="临界并发模拟。")
            self.assertEqual(self.probe.calls,1)
            counts=self.s.stats(mode=MODE)
            self.assertEqual(counts["events"],14)
            _,rows=self.s.recent_turns(mode=MODE)
            self.assertTrue(all(u.ref.operation!=op for u,_ in rows))
            self.probe.hook=None
            with self.assertRaises(ComponentCapacityBlocked):r.generate(self.access,op_id=op,prompt="临界并发模拟。")
            self.assertEqual(self.probe.calls,1)

    def test_successful_main_turn_optional_writes_skip_and_withdrawal_survives(self):
        with patch.object(native,"MAX_EVENTS",40),patch.object(native,"MAX_NODES",40):
            # 26 events; reserve10 => ordinary 30, primary 2 can commit;
            # 3 potential cognition events or17 working events cannot.
            for i in range(13):self.append(i)
            life=ComponentLifetime(self.s);r=self.runtime(lifetime=life)
            out=r.generate(self.access,op_id=uid(),prompt="我一直喜欢合成拼图。")
            self.assertEqual((out["annotations"],out["window"]),("capacity_skipped","capacity_skipped"))
            self.assertEqual(self.probe.calls,1)
            self.assertEqual(r.answer(self.access,out["answer"]),ACK)
            self.assertEqual(self.s.stats(mode=MODE)["events"],28)
            self.assertEqual(self.s.references("claim",mode=MODE)[1],())
            self.assertEqual(self.s.references("summary",mode=MODE)[1],())
            self.s.withdraw(uid(),"turn",out["user"].operation,mode=MODE)
            self.assertEqual(self.s.status(out["answer"],mode=MODE),"invalid")
            self.assertEqual(self.s.stats(mode=MODE)["events"],29)

    def test_gate_status_private_denied_and_costs_not_from_request(self):
        gate=ComponentCapacityGate(self.s)
        s=gate.status(allowed=True)
        self.assertTrue(s["ordinaryAllowed"])
        self.assertNotIn("pair",s)
        self.assertEqual(s["withdrawalEventReserve"],2500)
        with self.assertRaisesRegex(ValueError,"ordinary_capacity_owner_only"):gate.status(allowed=True,mode="private")
        with self.assertRaisesRegex(ValueError,"invalid_capacity_effect"):
            with gate.optional("untrusted",allowed=True):pass


class CloudGate(unittest.TestCase):
    setUp=CloudFixture.setUp
    access=CloudFixture.access
    open=CloudFixture.open
    provider=CloudFixture.provider
    run_cloud=CloudFixture.run_cloud
    seed=CloudFixture.seed

    def test_near_cap_cloud_refuses_before_daily_debit_and_provider(self):
        with patch.object(native,"MAX_EVENTS",12),patch.object(native,"MAX_NODES",12):
            for _ in range(4):self.seed()
            with self.assertRaises(ComponentCapacityBlocked):self.run_cloud()
            self.assertEqual(self.calls,[])
            self.assertEqual(self.budget.status()["used"],0)
            self.assertEqual(self.store.stats(mode=MODE)["events"],8)

    def test_capacity_lost_after_debit_never_posts_or_refunds(self):
        with patch.object(native,"MAX_EVENTS",20),patch.object(native,"MAX_NODES",20):
            for _ in range(6):self.seed()
            debit=self.budget.debit
            def consume_capacity(*args,**kw):
                result=debit(*args,**kw)
                self.seed()
                return result
            with patch.object(self.budget,"debit",side_effect=consume_capacity):
                with self.assertRaises(ComponentCapacityBlocked):self.run_cloud()
            self.assertEqual(self.calls,[])
            self.assertEqual(self.budget.status()["used"],1)
            self.assertEqual(self.store.stats(mode=MODE)["events"],14)

    def test_cloud_result_after_other_capacity_change_not_committed_or_repeated(self):
        with patch.object(native,"MAX_EVENTS",20),patch.object(native,"MAX_NODES",20):
            for _ in range(6):self.seed()
            op=uid();self.hook=lambda event:(self.seed(),None)[1]
            with self.assertRaises(ComponentCapacityBlocked):self.run_cloud(op=op)
            self.assertEqual(len(self.calls),1)
            self.assertEqual(self.budget.status()["used"],1)
            self.assertEqual(self.store.stats(mode=MODE)["events"],14)
            _,rows=self.store.recent_turns(mode=MODE)
            self.assertTrue(all(u.ref.operation!=op for u,_ in rows))
            with self.assertRaises(ComponentCapacityBlocked):self.run_cloud(op=op)
            self.assertEqual(len(self.calls),1)
            self.assertEqual(self.budget.status()["used"],1)


class SummaryGate(unittest.TestCase):
    setUp=SummaryFixture.setUp
    prepare=SummaryFixture.prepare
    def test_summary_model_payload_not_released_at_reserve_boundary(self):
        with patch.object(native,"MAX_EVENTS",3):
            j=self.prepare()
            with self.assertRaises(ComponentCapacityBlocked):self.p.model_input(j,allowed=True)
            self.assertEqual(self.store.stats(mode=MODE)["events"],2)


class QQGate(unittest.TestCase):
    setUp=QQFixture.setUp
    fence=QQFixture.fence
    open=QQFixture.open
    event=QQFixture.event
    posts=QQFixture.posts
    get=QQFixture.get
    def fill(self,n):
        for i in range(n):
            self.store.append_turn(uid(),f"合成QQ预填{i}。",ACK,context=self.store.freeze([],mode=MODE),mode=MODE)

    def test_ordinary_qq_near_cap_no_model_no_notice_no_transport(self):
        with patch.object(native,"MAX_EVENTS",12),patch.object(native,"MAX_NODES",12):
            self.fill(4)
            self.assertEqual(self.channel.on_message(self.event()),"accepted")
            self.assertEqual(self.channel.process_once(),"component_ordinary_capacity_reserved")
            self.assertEqual(self.backend.calls,[])
            self.assertEqual(self.posts(),[])
            self.assertEqual(self.store.stats(mode=MODE)["events"],8)
            self.assertEqual(self.channel.on_message(self.event()),"duplicate")

    def test_main_commit_survives_capacity_lost_before_qq_send(self):
        with patch.object(native,"MAX_EVENTS",40),patch.object(native,"MAX_NODES",40):
            self.fill(13)
            original=self.runtime.answer
            def after_commit(*args):
                answer=original(*args)
                for i in range(2):
                    self.store.append_agenda(uid(),uid(),f"合成并发日程{i}",mode=MODE)
                return answer
            with patch.object(self.runtime,"answer",side_effect=after_commit):
                self.assertEqual(self.channel.on_message(self.event()),"accepted")
                self.assertEqual(self.channel.process_once(),"component_ordinary_capacity_reserved")
            self.assertEqual(len(self.backend.calls),1)
            self.assertEqual(self.posts(),[])
            self.assertEqual(self.store.stats(mode=MODE)["events"],30)
            u,a=self.get()
            self.assertEqual(self.store.status(a,mode=MODE),"eligible")
            self.store.withdraw(uid(),"turn",u.operation,mode=MODE)
            self.assertEqual(self.store.status(a,mode=MODE),"invalid")


class ProactiveGate(unittest.TestCase):
    setUp=ProactiveFixture.setUp
    agenda=ProactiveFixture.agenda
    turn=ProactiveFixture.turn
    dispatch=ProactiveFixture.dispatch
    transport=ProactiveFixture.transport
    def test_queued_proactive_near_cap_no_decision_or_transport(self):
        with patch.object(native,"MAX_EVENTS",8),patch.object(native,"MAX_NODES",8):
            self.agenda()
            self.assertEqual(self.adapter.offer_current("owner"),("queued",))
            self.turn("合成输入一");self.turn("合成输入二")
            self.agenda(state="closed")
            self.assertEqual(self.a.stats(mode=MODE)["events"],6)
            def never(*_):self.fail("no proactive provider permitted at capacity boundary")
            self.assertEqual(self.dispatch(decide=never,transport=never),"component_ordinary_capacity_reserved")
            self.assertEqual(self.sent,[])


if __name__=="__main__":unittest.main()
