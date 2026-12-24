"""Preemptible idle compression, actual fixed-loopback fake model and HTTPS UI."""
from contextlib import nullcontext
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event,Lock,Thread
from time import monotonic,sleep
from unittest import TestCase
from unittest.mock import patch
from uuid import uuid4

from amadeus.web_amf2_runtime import LocalAccess,LoopbackModel
from amadeus.web_component_daily import preview
from amadeus.web_component_evidence_reply import ComponentEvidenceReply
from amadeus.web_component_idle_summary import IdleSummaryHost
from amadeus.web_component_lifetime import ComponentLifetime
from amadeus.web_component_summary_orchestration import ComponentSummaryOrchestrator,recent_summary_refs
from amadeus.web_component_summary_plan import SYSTEM
from amadeus.web_live_preview import _make_ca_and_leaf
from amadeus.web_memory_component_store import ComponentStore
from research.clients.web_amf2_runtime213 import Browser
from tests import test_pc_offline_dialogue as fakepc

TEXT="这一批资料先看波形，再处理接口。"
REPLY={"ja":"はい。","zh":"知道了。","face":"neutral","motion":"none"}
def uid():return str(uuid4())


class SyntheticWire:
    """Actual HTTP request through trusted backend; no real model or network service."""
    def __init__(self,test):
        self.server,_,self.release=test.enterContext(fakepc.fake(weights=True))
        self.model=LoopbackModel(fakepc.MODEL)
        self._call=self.model._backend._call
        self.hold=False;self.summary_enter=Event();self.summary_exit=Event()
        self.model_calls=[];self._lock=Lock();self.active=0;self.max_active=0
        self.hook=None
        test.enterContext(patch.object(self.model._backend,"_call",side_effect=self.call))

    def call(self,path,data,*,cancel=None):
        if path!="/api/chat":return self._call(path,data,cancel=cancel)
        summary=data["messages"][0]["content"]==SYSTEM
        with self._lock:
            self.active+=1;self.max_active=max(self.max_active,self.active)
            self.model_calls.append("summary" if summary else "answer")
        try:
            if summary:
                rows=json.loads(data["messages"][-1]["content"])
                hit=next((r for r in rows if TEXT in r["text"]),None)
                self.server.model_reply={"items":[{"slot":hit["slot"],"category":"next_step","quote":"先看波形"}]} if hit else {"items":[]}
                self.server.hold=self.hold
                self.summary_enter.set()
            else:
                self.server.model_reply=REPLY;self.server.hold=False
            result=self._call(path,data,cancel=cancel)
            if summary and self.hook:self.hook()
            return result
        finally:
            if summary:self.server.hold=False
            with self._lock:self.active-=1
            if summary:self.summary_exit.set()


def waited(predicate,seconds=6.0):
    end=monotonic()+seconds
    while monotonic()<end:
        if predicate():return True
        sleep(.02)
    return bool(predicate())


class Idle(TestCase):
    def setUp(self):
        p=Path(self.enterContext(TemporaryDirectory())).resolve()
        self.store=ComponentStore.initialize(p/"db",p/"floor",pair=uid(),node="pc")
        self.addCleanup(self.store.close)
        self.life=ComponentLifetime(self.store);self.wire=SyntheticWire(self)
        self.host=IdleSummaryHost(self.store,idle_grace=.4)
        self.addCleanup(self.host.close)
        self.summary=ComponentSummaryOrchestrator(self.store,self.wire.model)
        self.r=ComponentEvidenceReply(self.store,self.wire.model,lifetime=self.life,enabled=True,
            summary_orchestrator=self.summary,inference_host=self.host)
        self.access=LocalAccess("pc",nullcontext)

    def seed(self,t):
        return self.store.append_turn(uid(),t,"はい。｜知道了。",context=self.store.freeze((),mode="normal"),mode="normal")

    def ask(self,text,*,runtime=None,**kw):
        return (runtime or self.r).generate(self.access,op_id=uid(),prompt=text,**kw)

    def departure(self):
        pair=self.seed(TEXT)
        first=self.ask("我们继续这项工作。",recent=[pair])
        self.assertEqual(first["summaryState"],"no_departure")
        out=self.ask("目前转到其余项目。",recent=[])
        self.assertEqual(out["summaryState"],"queued")
        self.assertIsNone(out["summaryCreated"])
        # Foreground returned before the idle dispatch and can be read now.
        self.assertEqual(self.wire.model_calls,["answer","answer"])
        self.assertEqual(self.r.answer(self.access,out["answer"]),"はい。｜知道了。")
        return pair,out

    def extracts(self):
        return recent_summary_refs(self.store,self.life,stream="pc",allowed=True)

    def test_saved_after_foreground_returns_and_sources_in_next_turn(self):
        pair,out=self.departure()
        self.assertTrue(waited(lambda:self.host.status()["state"]=="saved"))
        self.assertEqual(len(self.extracts()),1)
        self.assertEqual(self.wire.model_calls,["answer","answer","summary"])
        self.assertEqual(self.wire.max_active,1)
        new=self.ask("继续原来的工作。",recent=[])
        self.assertIn("extract",new["groups"])
        self.assertEqual(self.store.status(out["answer"],mode="normal"),"eligible")
        self.store.withdraw(uid(),"turn",pair[0].operation,mode="normal")
        self.assertEqual(self.extracts(),())

    def test_new_foreground_before_idle_drops_queue_no_retry(self):
        pair,out=self.departure()
        new=self.ask("现在请立即处理下一件事情。",recent=[])
        self.assertEqual(self.store.status(new["answer"],mode="normal"),"eligible")
        sleep(.55)
        self.assertEqual(self.wire.model_calls,["answer","answer","answer"])
        self.assertEqual(self.extracts(),())
        self.assertFalse(self.host.status()["queued"])

    def test_active_secondary_http_is_preempted_across_runtime_same_model(self):
        self.wire.hold=True
        pair,out=self.departure()
        self.assertTrue(self.wire.summary_enter.wait(4))
        # Another surface/model runtime gets the same host admission lane.
        other=ComponentEvidenceReply(self.store,self.wire.model,enabled=True,inference_host=self.host)
        new=self.ask("有新输入，马上回答。",runtime=other,recent=[])
        self.assertTrue(self.wire.summary_exit.is_set())
        self.assertEqual(self.wire.max_active,1)
        self.assertEqual(self.wire.model_calls,["answer","answer","summary","answer"])
        self.assertEqual(self.store.status(new["answer"],mode="normal"),"eligible")
        self.assertEqual(self.extracts(),())
        self.assertEqual(self.host.status()["state"],"cancelled")

    def test_queued_revision_change_prevents_secondary_request(self):
        _,out=self.departure()
        self.seed("另一笔原生修订。")
        self.assertTrue(waited(lambda:self.host.status()["state"]=="not_saved"))
        self.assertEqual(self.wire.model_calls,["answer","answer"])
        self.assertEqual(self.extracts(),())
        self.assertEqual(self.store.status(out["answer"],mode="normal"),"eligible")

    def test_weights_change_before_dispatch_never_uses_other_weights(self):
        self.departure();self.wire.server.digest="b"*64
        self.assertTrue(waited(lambda:self.host.status()["state"]=="weights_changed"))
        self.assertEqual(self.wire.model_calls,["answer","answer"])
        self.assertEqual(self.extracts(),())

    def test_inflight_revision_change_refuses_final_native_append(self):
        _,out=self.departure()
        self.wire.hook=lambda:self.seed("在压缩回执前发生的修订。")
        self.assertTrue(waited(lambda:self.host.status()["state"]=="not_saved"))
        self.assertEqual(self.wire.model_calls,["answer","answer","summary"])
        self.assertEqual(self.extracts(),())
        self.assertEqual(self.store.status(out["answer"],mode="normal"),"eligible")

    def test_cancelled_by_epoch_and_join_before_store_close(self):
        self.wire.hold=True
        self.departure();self.assertTrue(self.wire.summary_enter.wait(4))
        self.r.clear() # private/logout/persona/route transitions call clear/cancel
        self.host.close()
        self.assertTrue(self.wire.summary_exit.is_set())
        self.assertFalse(self.host._worker.is_alive())
        self.assertEqual(self.host.status()["state"],"closed")
        self.assertEqual(self.extracts(),())
        with self.assertRaisesRegex(ValueError,"component_access_unavailable"):
            self.ask("关闭后不再派发。",recent=[])


    def test_noncooperative_idle_does_not_start_parallel_foreground(self):
        # Defensive scheduling unit: even if a callback ignores cancellation
        # (unlike the tested actual cancellable HTTP), do not launch foreground
        # inference in parallel. The host exit waits for the owned callback.
        _,answer=self.seed("用于抢占门禁的合成原生回答。")
        host=IdleSummaryHost(self.store,idle_grace=.02,foreground_wait=.1)
        entered,release=Event(),Event();calls=[]
        def stuck(cancel):
            calls.append("idle");entered.set();release.wait(2);return "empty"
        try:
            with host.foreground(Event()):
                self.assertEqual(host.offer(answer,stuck,Event()),"queued")
            self.assertTrue(entered.wait(1))
            with self.assertRaisesRegex(ValueError,"component_local_busy"):
                with host.foreground(Event()):calls.append("parallel")
            self.assertEqual(calls,["idle"])
            self.assertTrue(host.status()["running"])
        finally:
            release.set();host.close()
        self.assertFalse(host._worker.is_alive())
        self.assertEqual(calls,["idle"])


class DailyHTTPS(TestCase):
    @classmethod
    def setUpClass(cls):
        d=cls.enterClassContext(TemporaryDirectory());cls.ca,cls.cert,cls.key=_make_ca_and_leaf(d)

    def test_actual_user_entry_reply_then_idle_private_preempt_and_shutdown_join(self):
        wire=SyntheticWire(self);wire.hold=True
        with preview("synthetic-only-long-password",self.cert,self.key,
                     models=[wire.model],memory_summary_models=(wire.model.model,)) as server:
            worker=server.daily.idle_summary
            b=Browser(server,self.ca)
            self.assertEqual(b.post("login",{"device_name":"临时窗口","password":"synthetic-only-long-password"})[0],200)
            def ask(text):
                code,v=b.post("current76/new",{"op_id":uid(),"text":text,"confirm_current_text":True})
                self.assertEqual(code,200,v)
                return v["turn"]
            ask(TEXT+"x"*380)
            ask("还要逐一检查其他测量结果。"+"y"*420)
            k=None
            for n in range(8):
                k=ask("此时另有一项正在处理的普通合成内容"+str(n)+"z"*520)
                if worker.status()["queued"]:break
            self.assertIsNotNone(k)
            self.assertTrue(worker.status()["queued"],worker.status())
            # Actual HTTPS reply has already returned.  Show is available even
            # while the low-priority summary model socket is deliberately slow.
            self.assertEqual(b.post("current76/show",{"turn":k})[0],200)
            self.assertTrue(wire.summary_enter.wait(5))
            self.assertEqual(b.post("current76/show",{"turn":k})[0],200)
            self.assertEqual(b.post("live/private/mode",{"enabled":True})[0],200)
            self.assertTrue(waited(lambda:not worker.status()["running"]))
            self.assertTrue(wire.summary_exit.is_set())
            self.assertEqual(worker.status()["state"],"cancelled")
            self.assertEqual(recent_summary_refs(server.daily.store,server.daily.run.lifetime,stream="pc",allowed=True),())
            self.assertEqual(b.post("live/private/mode",{"enabled":False})[0],200)
            self.assertEqual(b.post("current76/show",{"turn":ask("普通新消息。")})[0],200)
            self.assertEqual(wire.max_active,1)
        self.assertEqual(worker.status()["state"],"closed")
        self.assertFalse(worker._worker.is_alive())
