"""Pure fake provider + real s5 and existing SQLite daily admission; no network."""
from contextlib import nullcontext,closing
from datetime import datetime,timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event,RLock
from unittest.mock import patch
from uuid import uuid4
import json
import sqlite3
import unittest
from amadeus.qq_cloud_budget import DailyQQCloudBudget
from amadeus.qq_core import _event_op
from amadeus.web_memory_component_store import ComponentStore
from amadeus.web_component_current_cloud import ComponentCloudCurrent,CloudCurrentAccess,PROMPT
from amadeus.web_component_evidence_reply import ComponentEvidenceReply
from amadeus.web_amf2_runtime import LocalAccess
from research.clients.web_amf2_runtime213 import SyntheticLocal

def uid():return str(uuid4())

class TestCloud239(unittest.TestCase):
    def setUp(self):
        self.root=Path(self.enterContext(TemporaryDirectory())).resolve();pair=uid()
        self.store=ComponentStore.initialize(self.root/"a",self.root/"af",pair=pair,node="cloud")
        self.peer=ComponentStore.initialize(self.root/"b",self.root/"bf",pair=pair,node="pc")
        self.addCleanup(self.store.close);self.addCleanup(self.peer.close)
        self.owner="owner";self.model="qwen-flash";self.workspace="llm-qq239"
        self.host=self.workspace+".cn-beijing.maas.aliyuncs.com";self.route="/compatible-mode/v1/chat/completions"
        self.bpath=self.root/"daily";DailyQQCloudBudget.initialize(self.bpath,self.owner,self.model,self.workspace,16)
        self.now=datetime(2026,12,24,4,tzinfo=timezone.utc).timestamp()
        self.clock=lambda:self.now
        self.budget=DailyQQCloudBudget(self.bpath,self.owner,self.clock)
        self.calls=[];self.hook=None;self.no_guard=False;self.twice=False
        self.stamp=1;self.online=False;self.gate=RLock();self.adapter=self.open()
        self.enterContext(patch("http.client.HTTPSConnection",side_effect=AssertionError("network forbidden")))
    def access(self,reason="pc_offline",**kw):
        opts=dict(owner=self.owner,channel="qq",reason=reason,guard=lambda:self.gate,
                  permission_stamp=lambda o:self.stamp if o==self.owner else None,pc_online=lambda:self.online)
        opts.update(kw);return CloudCurrentAccess(**opts)
    def open(self,enabled=True,budget=None):
        return ComponentCloudCurrent(self.store,budget or self.budget,owner_id=self.owner,provider=self.provider,enabled=enabled)
    def provider(self,host,path,body,event,guard):
        if not self.no_guard:guard()
        if self.twice:guard()
        self.calls.append((host,path,json.loads(body),self.budget.status()["used"]))
        if self.hook:
            altered=self.hook(event)
            if altered is not None:return altered
        request=json.loads(body)
        return json.dumps({"model":request["model"],"object":"chat.completion","choices":[{"index":0,
          "finish_reason":"stop","message":{"role":"assistant","content":json.dumps({"ja":"はい。","zh":"明白。"},ensure_ascii=False)}}],
          "usage":{"prompt_tokens":100,"completion_tokens":10,"total_tokens":110}},ensure_ascii=False).encode()
    def run_cloud(self,text="本条合成输入",op=None,access=None,**kw):
        op=op or uid();return self.adapter.generate(access or self.access(),op_id=op,prompt=text,**kw)
    def seed(self):
        return self.store.append_turn(uid(),"PRIVATE_OLD_SYNTHETIC_TOKEN","はい。｜旧记录。",context=self.store.freeze([],mode="normal"),mode="normal")
    def sync(self):
        for a,b in ((self.store,self.peer),(self.peer,self.store)):
            after=b.stats(mode="normal")["received"]
            while batch:=a.export(after,mode="normal"):
                b.ingest(batch,authenticated_peer=a.node,mode="normal");after+=len(batch)

    def test_payload_current_only_actual_user_dependency_same_store_web(self):
        old=self.seed()
        self.budget.debit("proactive:prior-spent",self.model,self.host,self.route)
        result=self.run_cloud("当前合成请求")
        self.assertEqual(result["route"],"cloud_current_only");self.assertEqual(result["history"],0)
        h,p,q,used=self.calls[-1]
        self.assertEqual((h,p,used),(self.host,self.route,2))
        self.assertEqual(q["messages"],[{"role":"system","content":PROMPT},{"role":"user","content":"当前合成请求"}])
        self.assertEqual((q["enable_search"],q["enable_thinking"],q["stream"],q["n"]),(False,False,False,1))
        self.assertNotIn("PRIVATE_OLD_SYNTHETIC_TOKEN",repr(q));self.assertNotIn(self.owner,repr(q))
        self.assertEqual(self.store.describe(result["answer"],mode="normal").parents,(result["user"],))
        runtime=ComponentEvidenceReply(self.store,SyntheticLocal(),enabled=True)
        self.assertEqual(runtime.answer(LocalAccess("web",nullcontext),result["answer"]),"はい。｜明白。")
        self.store.withdraw(uid(),"turn",old[0].operation,mode="normal") # not depended on by this cloud answer
        self.assertEqual(self.store.status(result["answer"],mode="normal"),"eligible")
        self.sync()
        self.assertEqual(self.peer.read(result["answer"],mode="normal"),"はい。｜明白。")
        self.peer.withdraw(uid(),"turn",result["user"].operation,mode="normal");self.sync()
        self.assertEqual(self.store.status(result["answer"],mode="normal"),"invalid")
    def test_default_off_web_private_unknown_online_only_explicit_allowed(self):
        disabled=self.open(enabled=False)
        with self.assertRaisesRegex(ValueError,"cloud_current_disabled"):disabled.generate(self.access(),op_id=uid(),prompt="测试")
        for mode in ({"channel":"web"},{"mode":"private"},{"owner":"other"},{"reason":"local_error"}):
            with self.assertRaisesRegex(ValueError,"cloud_current_qq_only"):self.run_cloud(access=self.access(**mode))
        for status in (None,True,"offline",0):
            self.online=status
            with self.assertRaisesRegex(ValueError,"cloud_offline_unproven"):self.run_cloud()
        self.assertEqual(self.calls,[]);self.assertEqual(self.budget.status()["used"],0)
        self.online=True;res=self.run_cloud(access=self.access("explicit"));self.assertEqual(res["route"],"cloud_current_only")
    def test_legacy_spent_and_16_boundary_shared_across_restart(self):
        old=_event_op(self.owner,"existing")
        self.budget.debit("reply:"+old,self.model,self.host,self.route)
        for i in range(14):self.budget.debit("proactive:"+str(i),self.model,self.host,self.route)
        with self.assertRaisesRegex(ValueError,"already_spent"):self.run_cloud(op=old)
        op=uid();self.run_cloud(op=op)
        self.assertEqual(self.calls[-1][-1],16)
        self.adapter=self.open(budget=DailyQQCloudBudget(self.bpath,self.owner,self.clock))
        with self.assertRaisesRegex(ValueError,"component_op_used"):self.run_cloud(op=op)
        with self.assertRaisesRegex(ValueError,"quota_exhausted"):self.run_cloud()
        self.assertEqual(len(self.calls),1);self.assertEqual(self.budget.status()["used"],16)
    def test_timeout_uncertain_spent_no_commit_no_retry_new_day(self):
        op=uid()
        def timeout(e):raise TimeoutError("unknown")
        self.hook=timeout
        with self.assertRaises(TimeoutError):self.run_cloud(op=op)
        self.assertEqual(self.budget.status()["used"],1)
        self.assertEqual(self.store.references("user",mode="normal")[1],())
        self.now+=86400;self.adapter=self.open(budget=DailyQQCloudBudget(self.bpath,self.owner,self.clock))
        with self.assertRaisesRegex(ValueError,"already_spent"):self.run_cloud(op=op)
        self.assertEqual(len(self.calls),1)
    def test_cancellation_route_and_epoch_change_no_commit_no_refund(self):
        e=Event();e.set()
        with self.assertRaisesRegex(ValueError,"disabled"):self.run_cloud(cancel=e)
        e.clear()
        self.hook=lambda e:e.set()
        with self.assertRaises(ValueError):self.run_cloud(cancel=e)
        self.assertEqual(self.store.references("user",mode="normal")[1],())
        self.assertEqual(self.budget.status()["used"],1)
        self.hook=lambda e:setattr(self,"stamp",2)
        with self.assertRaisesRegex(ValueError,"not_authorized"):self.run_cloud()
        self.assertEqual(self.budget.status()["used"],2)
        self.hook=lambda e:setattr(self,"online",True)
        with self.assertRaisesRegex(ValueError,"offline_unproven"):self.run_cloud()
        self.assertEqual(self.budget.status()["used"],3)
        self.assertEqual(self.store.references("user",mode="normal")[1],())
    def test_grant_revocation_source_change_and_invalid_model_reply(self):
        self.hook=lambda e:self.seed() and None
        with self.assertRaisesRegex(ValueError,"stale_component_context"):self.run_cloud()
        self.assertEqual(len(self.store.references("user",mode="normal")[1]),1)
        self.hook=lambda e: b'{"model":"different","choices":[]}'
        with self.assertRaisesRegex(ValueError,"invalid_reply"):self.run_cloud()
        self.hook=lambda e:self.budget.revoke()
        with self.assertRaisesRegex(ValueError,"not_authorized"):self.run_cloud()
        self.assertEqual(self.budget.status()["used"],3)
        self.assertEqual(len(self.store.references("user",mode="normal")[1]),1)
    def test_no_provider_guard_no_commit_and_duplicate_guard_rejected(self):
        self.no_guard=True
        with self.assertRaisesRegex(ValueError,"guard_missing"):self.run_cloud()
        self.no_guard=False;self.twice=True
        with self.assertRaisesRegex(ValueError,"duplicate_transport"):self.run_cloud()
        self.assertEqual(self.budget.status()["used"],2)
        self.assertEqual(self.store.references("user",mode="normal")[1],())
    def test_fixed_successor_only_if_preexisting_exact_grant_and_strict_reply(self):
        f=self.root/"successor";DailyQQCloudBudget.initialize(f,self.owner,"qwen3.8-flash",self.workspace,16)
        successor=DailyQQCloudBudget(f,self.owner,self.clock)
        self.budget=successor;self.adapter=self.open(budget=successor)
        out=self.run_cloud(access=self.access("explicit"))
        q=self.calls[-1][2];self.assertEqual(q["model"],"qwen3.8-flash")
        self.assertIn("max_completion_tokens",q);self.assertNotIn("max_tokens",q)
        self.assertEqual(q["messages"][0]["content"],PROMPT)
        self.assertEqual(out["history"],0)

    def test_lost_durable_reservation_or_grant_after_debit_abstains_before_provider(self):
        original=self.budget.debit
        def debit_then_corrupt(*args):
            original(*args)
            # Deliberately damage only this isolated test SQLite after its debit.
            # A lost exact reservation must not be mistaken for authorization.
            with closing(sqlite3.connect(self.bpath)) as db,db:db.execute("DELETE FROM spent")
        self.budget.debit=debit_then_corrupt
        with self.assertRaisesRegex(ValueError,"lost_reservation"):self.run_cloud()
        self.assertEqual(self.calls,[])
        self.budget.debit=original
        def debit_revoke(*args):
            original(*args);self.budget.revoke()
        self.budget.debit=debit_revoke
        with self.assertRaisesRegex(ValueError,"not_authorized"):self.run_cloud()
        self.assertEqual(self.calls,[])
        self.assertEqual(self.budget.status()["used"],1)
        self.assertEqual(self.store.references("user",mode="normal")[1],())
