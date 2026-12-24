"""Actual native s5 reply/index/planner/lifetime/QQ-channel + mTLS integrated fixture."""
from contextlib import nullcontext
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from unittest import TestCase
from uuid import uuid4
from amadeus.web_memory_component_store import ComponentStore
from amadeus.web_component_transport import ComponentLink,PeerReceipt
from amadeus.web_component_evidence_reply import ComponentEvidenceReply
from amadeus.web_component_lifetime import ComponentLifetime
from amadeus.web_memory_component_index import ComponentMemoryIndex
from amadeus.web_amf2_runtime import LocalAccess
from amadeus.web_amf2_planner import AMF2LocalPlanner
from amadeus.web_pc_bridge import LocalPCExecutor
from research.clients.web_tls_fixture import make_test_pair


class LocalModel:
    model="fixture-local231"
    def __init__(self):self.inputs=[]
    def ready(self):return True
    def generate(self,ctx,prompt,cancel):
        self.inputs.append((ctx,prompt))
        if "二号抽屉" in ctx.system_prompt:return "二番目の引き出し。｜在二号抽屉。"
        return "そう。｜知道了。"


class Planner(LocalPCExecutor):
    def __init__(self):self.calls=[]
    def catalog(self):
        return {"online":True,"node_name":"fixture","memory_plan_ready":True,
                "llm_models":["fixture-local231"],"memory_plan_models":["fixture-local231"]}
    def run_memory_plan(self,model,prompt,cancel):
        self.calls.append(prompt)
        if prompt=="你记得上次放哪儿吗？":
            return {"queries":["备用探针"],"remember":None}
        if prompt=="我一直喜欢素描。":
            return {"queries":[],"remember":{"category":"interest","quote":prompt}}
        return {"queries":[],"remember":None}


class Integrated(TestCase):
    def setUp(self):
        root=Path(self.enterContext(TemporaryDirectory())).resolve();pair=str(uuid4());certs=root/"certs";certs.mkdir()
        self.cc,self.pc_cfg=make_test_pair(certs)
        self.cloud=ComponentStore.initialize(root/"cloud.db",root/"cloud.floor",pair=pair,node="cloud")
        self.pc=ComponentStore.initialize(root/"pc.db",root/"pc.floor",pair=pair,node="pc")
        self.addCleanup(self.cloud.close);self.addCleanup(self.pc.close)
        self.cl=ComponentLink(self.cloud,PeerReceipt.initialize(root/"cloud.receipt",self.cloud))
        self.pl=ComponentLink(self.pc,PeerReceipt.initialize(root/"pc.receipt",self.pc))
        self.server=self.enterContext(self.cl.listener(port=0,config=self.cc))
        t=Thread(target=self.server.serve_forever,kwargs={"poll_interval":.02},daemon=True);t.start()
        def stop():
            self.server.shutdown();t.join(2)
        self.addCleanup(stop)
        self.aix=ComponentMemoryIndex.initialize(root/"cloud-index.db",self.cloud)
        self.bix=ComponentMemoryIndex.initialize(root/"pc-index.db",self.pc)
        self.addCleanup(self.aix.close);self.addCleanup(self.bix.close)
        self.al=ComponentLifetime(self.cloud);self.bl=ComponentLifetime(self.pc)
        self.am=LocalModel();self.bm=LocalModel()
        self.ap=Planner();self.bp=Planner()
        self.ar=ComponentEvidenceReply(self.cloud,self.am,enabled=True,index=self.aix,lifetime=self.al,
            planner=AMF2LocalPlanner(self.ap,self.am.model,enabled=True),auto_cognition=True)
        self.br=ComponentEvidenceReply(self.pc,self.bm,enabled=True,index=self.bix,lifetime=self.bl,
            planner=AMF2LocalPlanner(self.bp,self.bm.model,enabled=True))
        self.web=LocalAccess("web",nullcontext);self.qq=LocalAccess("qq",nullcontext)
    def sync(self):
        for _ in range(30):
            if self.pl.sync_once(port=self.server.server_port,config=self.pc_cfg)["settled"]:return
        self.fail("did not settle")
    def test_model_selected_cross_channel_old_recall_and_native_withdrawal(self):
        first=self.ar.generate(self.web,op_id=str(uuid4()),prompt="备用探针放在二号抽屉。")
        for i in range(35):
            self.cloud.append_turn(str(uuid4()),"独立合成近况 "+str(i),"はい。｜知道了。",context=self.cloud.freeze((),mode="normal"),mode="normal")
        self.sync()
        result=self.br.generate(self.qq,op_id=str(uuid4()),prompt="你记得上次放哪儿吗？")
        self.assertIn("二号抽屉",self.br.answer(self.qq,result["answer"]))
        self.assertEqual(self.bp.calls,["你记得上次放哪儿吗？"])
        self.assertIn(first["user"],self.pc.describe(result["answer"],mode="normal").parents)
        self.assertGreater(result["recent"],0)
        self.sync()
        self.assertEqual(self.cloud.read(result["answer"],mode="normal"),self.br.answer(self.qq,result["answer"]))
        self.cloud.withdraw(str(uuid4()),"turn",first["user"].operation,mode="normal")
        self.sync()
        for s in (self.cloud,self.pc):
            self.assertEqual(s.status(result["answer"],mode="normal"),"invalid")
            self.assertEqual(s.read(result["user"],mode="normal"),"你记得上次放哪儿吗？")
        self.assertEqual(self.bix.retrieve(["备用探针"],mode="normal").refs,())
    def test_low_risk_auto_cognition_cross_node_and_revoke(self):
        result=self.ar.generate(self.web,op_id=str(uuid4()),prompt="我一直喜欢素描。")
        self.assertEqual(self.ap.calls,["我一直喜欢素描。"])
        refs=self.ar.cognition.approved_refs(allowed=True)
        self.assertEqual(len(refs),1)
        grant=refs[0]
        item=self.ar.cognition.project_approved(grant,allowed=True)
        self.assertEqual(item["quote"],"我一直喜欢素描。")
        self.al.set_policy(grant,importance="important",allowed=True,proactive=False)
        self.sync()
        generated=self.br.generate(self.qq,op_id=str(uuid4()),prompt="聊聊今天的安排。")
        self.assertIn("素描",self.bm.inputs[-1][0].system_prompt)
        self.assertIn(grant,self.pc.describe(generated["answer"],mode="normal").parents)
        self.ar.cognition.revoke_grant(grant,allowed=True)
        self.sync()
        for s in (self.cloud,self.pc):
            self.assertEqual(s.status(generated["answer"],mode="normal"),"invalid")
            self.assertEqual(s.read(result["user"],mode="normal"),"我一直喜欢素描。")