from contextlib import nullcontext
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from unittest import TestCase
from uuid import uuid4
import time
from amadeus.web_memory_component_store import ComponentStore
from amadeus.web_component_evidence_reply import ComponentEvidenceReply
from amadeus.web_component_bridge_model import ComponentBridgeModel
from amadeus.web_amf2_runtime import LocalAccess
from amadeus.web_pc_bridge import PCBridgeHub


class BridgeModel(TestCase):
    def setUp(self):
        root=Path(self.enterContext(TemporaryDirectory())).resolve()
        self.s=ComponentStore.initialize(root/"cloud.db",root/"witness",pair=str(uuid4()),node="cloud")
        self.addCleanup(self.s.close)
        self.source,_=self.s.append_turn(str(uuid4()),"备用探针放在第四格。","はい。｜知道。",context=self.s.freeze((),mode="normal"),mode="normal")
        self.hub=PCBridgeHub();self.model="fixture-local";self.backend=ComponentBridgeModel(self.hub,self.model)
        self.runtime=ComponentEvidenceReply(self.s,self.backend,enabled=True)
        self.access=LocalAccess("web",nullcontext)
    def packet(self):
        return {"version":1,"instance":"a"*32,"seq":1,"node_name":"synthetic-PC","llm_models":[self.model],
                "tts_voices":[],"asr_models":[],"active":None,"finish":None,"pull":False,
                "memory_plan_models":[self.model],"history_window_models":[self.model],"history_window_weights":{self.model:"a"*64}}
    def queued(self,pool,op,cancel):
        f=pool.submit(self.runtime.generate,self.access,op_id=op,prompt="探针的位置？",queries=["备用探针"],cancel=cancel)
        for _ in range(100):
            with self.hub._lock:
                if self.hub._jobs:return f
            if f.done():f.result()
            time.sleep(.02)
        cancel.set();self.fail("not queued")
    def test_cloud_uses_exactly_guarded_bridge_and_actual_native_history_refs(self):
        self.hub.exchange(self.packet());op=str(uuid4());cancel=Event()
        with ThreadPoolExecutor(1) as pool:
            f=self.queued(pool,op,cancel)
            try:
                job=self.hub.exchange(dict(self.packet(),seq=2,pull=True))["job"]
                self.assertEqual(job["kind"],"local_history_llm")
                self.assertIn("第四格",job["payload"]["messages"][0]["content"])
                self.assertEqual(job["payload"]["expected_weight"],"a"*64)
                result={"answer":"四段目です。｜在第四格。"}
                finish={"active":{"id":job["id"],"claim":job["claim"]},"finish":{"result":result}}
                self.assertTrue(self.hub.exchange(dict(self.packet(),seq=3,**finish))["finished"])
                o=f.result(3);self.assertIn("第四格",self.runtime.answer(self.access,o["answer"]))
                self.assertIn(self.source,self.s.describe(o["answer"],mode="normal").parents)
            finally:cancel.set()
    def test_legacy_bridge_never_receives_payload(self):
        p=self.packet();p.pop("history_window_weights")
        self.hub.exchange(p)
        with self.assertRaisesRegex(ValueError,"local_model_unavailable"):
            self.runtime.generate(self.access,op_id=str(uuid4()),prompt="探针？",queries=["备用探针"])
        self.assertFalse(self.hub._jobs)
    def test_changed_weight_at_claim_refuses_without_native_commit(self):
        self.hub.exchange(self.packet());op=str(uuid4());cancel=Event()
        with ThreadPoolExecutor(1) as pool:
            f=self.queued(pool,op,cancel)
            try:
                pull=dict(self.packet(),seq=2,pull=True,history_window_weights={self.model:"b"*64})
                self.assertIsNone(self.hub.exchange(pull)["job"])
                with self.assertRaises(ValueError):f.result(3)
                self.assertFalse(any(r.operation==op for r in self.s.references("user",mode="normal")[1]))
            finally:cancel.set()
    def test_source_withdrawn_during_bridge_result_refuses_commit(self):
        self.hub.exchange(self.packet());op=str(uuid4());cancel=Event()
        with ThreadPoolExecutor(1) as pool:
            f=self.queued(pool,op,cancel)
            try:
                job=self.hub.exchange(dict(self.packet(),seq=2,pull=True))["job"]
                self.s.withdraw(str(uuid4()),"turn",self.source.operation,mode="normal")
                finish={"active":{"id":job["id"],"claim":job["claim"]},"finish":{"result":{"answer":"四段目です。｜在第四格。"}}}
                self.hub.exchange(dict(self.packet(),seq=3,**finish))
                with self.assertRaises(ValueError):f.result(3)
                self.assertFalse(any(r.operation==op for r in self.s.references("user",mode="normal")[1]))
            finally:cancel.set()
