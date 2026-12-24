"""#262 explicit existing QQ-only history permission with actual native proofs."""
from dataclasses import replace
from unittest import TestCase
from uuid import uuid4
import json

from tests import test_web_component_current_cloud239 as fx
from amadeus.web_component_cloud_evidence import ComponentCloudEvidence,CloudEvidenceGrant
from amadeus.web_component_current_cloud import PROMPT
from amadeus.web_component_lifetime import ComponentLifetime
from amadeus.qq_cloud_budget import DailyQQCloudBudget
from amadeus.web_amf2_runtime import LocalAccess

def uid():return str(uuid4())


class CloudEvidenceTests(TestCase):
    open=fx.TestCloud239.open
    provider=fx.TestCloud239.provider
    access=fx.TestCloud239.access
    sync=fx.TestCloud239.sync
    seed=fx.TestCloud239.seed
    run_cloud=fx.TestCloud239.run_cloud

    def setUp(self):
        fx.TestCloud239.setUp(self)
        self.life=ComponentLifetime(self.store)
        self.grant=CloudEvidenceGrant(self.owner,"qq","grant-1",("core","raw","work"),self.store.pair,
                                      (self.model,self.host,self.route))
        self.confirmed=None;self.tick=0.
        self.adapter=self.history()
    def history(self,*,enabled=True,provider=None,budget=None):
        return ComponentCloudEvidence(self.store,budget or self.budget,owner_id=self.owner,
            provider=provider or self.provider,enabled=True,history_enabled=enabled,
            consent=lambda owner:self.grant if owner==self.owner else None,
            approved=lambda owner,view:owner==self.owner and view is self.confirmed,
            lifetime=self.life,monotonic=lambda:self.tick)
    def turn(self,words,parents=()):
        return self.store.append_turn(uid(),words,"はい。｜明白。",context=self.store.freeze(parents,mode="normal"),mode="normal")
    def core(self):
        u,a=self.turn("我的记录本是蓝色。")
        p=self.life.cognition.after_commit(u,a,stream="qq",allowed=True)[0]["proposal"]
        g=self.life.cognition.review(p,decision="approve",allowed=True)
        policy=self.life.set_policy(g,importance="important",proactive=False,allowed=True)
        return u,g,policy
    def work(self):
        first=self.turn("下一步：先核对蓝色记录本。")
        second=self.turn("继续。",first)
        self.life.observe_window([first],committed_user=second[0],committed_answer=second[1],stream="qq",allowed=True)
        third=self.turn("先不展开。")
        marker,=self.life.observe_window([],committed_user=third[0],committed_answer=third[1],stream="qq",allowed=True)
        return first[0],marker
    def preview(self,words="帮我回忆合成资料",**kwargs):
        return self.adapter.preview(self.access(),op_id=uid(),prompt=words,**kwargs)
    def generate(self,view,words="帮我回忆合成资料"):
        return self.adapter.generate(self.access(),op_id=view.operation,prompt=words,preview=view)

    def test_all_three_minimal_groups_preview_exact_post_and_peer_withdraw(self):
        u,g,p=self.core();w,m=self.work()
        raw,_=self.turn("合成原始事实：远处的海风。")
        other,_=self.turn("OMIT_THIS_SYNTHETIC_SECRET")
        view=self.preview(core=True,work=True,raw=[raw])
        self.assertEqual(self.calls,[]);self.assertEqual(self.budget.status()["used"],0)
        self.assertEqual({x.category for x in view.groups},{"core","work","raw"})
        self.assertTrue({u,g,p,w,m,raw}<=set(view.refs))
        self.assertNotIn(other,view.refs)
        self.assertLessEqual(view.history_bytes,self.grant.max_history_bytes)
        self.assertLessEqual(view.prompt_bytes,4096)
        self.assertEqual(view.daily_used,0);self.assertEqual(view.daily_cap,16)
        self.assertGreater(view.estimated_prompt_tokens,0)
        self.confirmed=view
        result=self.generate(view)
        self.assertEqual(result["route"],"cloud_explicit_evidence");self.assertEqual(result["history"],3)
        self.assertEqual(len(self.calls),1);h,path,body,used=self.calls[0]
        self.assertEqual((h,path,used),(self.host,self.route,1))
        self.assertEqual(len(body["messages"]),2);system=body["messages"][0]["content"]
        for group in view.groups:self.assertIn(group.exact_line,system)
        self.assertEqual(body["messages"][-1]["content"],"帮我回忆合成资料")
        self.assertNotIn("OMIT_THIS_SYNTHETIC_SECRET",system);self.assertNotIn(raw.key,system)
        self.assertIn("记录日不等于事件发生日",system)
        self.assertEqual(set(self.store.describe(result["answer"],mode="normal").parents),{*view.refs,result["user"]})
        self.sync()
        self.assertEqual(self.peer.read(result["answer"],mode="normal"),"はい。｜明白。")
        self.peer.withdraw(uid(),"turn",raw.operation,mode="normal");self.sync()
        self.assertEqual(self.store.status(result["answer"],mode="normal"),"invalid")
        with self.assertRaises(ValueError):self.generate(view)
        self.assertEqual(len(self.calls),1)

    def test_default_current_only_and_web_never_borrow_qq(self):
        source,_=self.seed()
        self.adapter.configure_history(False)
        with self.assertRaisesRegex(ValueError,"cloud_history_disabled"):self.preview(raw=[source])
        r=self.run_cloud("当前合成请求");self.assertEqual(r["route"],"cloud_current_only")
        self.assertEqual(self.calls[-1][2]["messages"][0]["content"],PROMPT)
        self.adapter.configure_history(True);self.grant=None
        with self.assertRaisesRegex(ValueError,"cloud_history_not_authorized"):self.preview(raw=[source])
        for kw in ({"channel":"web"},{"mode":"private"},{"owner":"other"}):
            with self.assertRaisesRegex(ValueError,"cloud_current_qq_only"):
                self.adapter.preview(self.access(**kw),op_id=uid(),prompt="合成",raw=[source])
            with self.assertRaisesRegex(ValueError,"cloud_current_qq_only"):
                self.adapter.generate(self.access(**kw),op_id=uid(),prompt="合成")
        self.assertEqual(len(self.calls),1)

    def test_grant_channel_pair_route_categories_and_budget_fail_before_debit(self):
        source,_=self.seed();base=self.grant
        self.grant=replace(base,categories=("core",))
        with self.assertRaisesRegex(ValueError,"category_not_authorized"):self.preview(raw=[source])
        self.grant=replace(base,pair=uid())
        with self.assertRaisesRegex(ValueError,"not_authorized"):self.preview(raw=[source])
        self.grant=replace(base,route=("qwen3.8-flash",self.host,self.route))
        with self.assertRaisesRegex(ValueError,"route_not_authorized"):self.preview(raw=[source])
        self.grant=replace(base,max_history_bytes=32)
        with self.assertRaisesRegex(ValueError,"budget_exceeded"):self.preview(raw=[source])
        self.grant=base
        long,_=self.turn("合成大段正文"*250)
        with self.assertRaisesRegex(ValueError,"budget_exceeded"):self.preview(raw=[long])
        self.assertEqual(self.calls,[]);self.assertEqual(self.budget.status()["used"],0)

    def test_preview_exact_single_use_prompt_approval_and_expiry(self):
        source,_=self.seed()
        view=self.preview(raw=[source])
        self.confirmed=None
        with self.assertRaisesRegex(ValueError,"preview_not_approved"):self.generate(view)
        self.confirmed=view
        with self.assertRaisesRegex(ValueError,"preview_invalid"):self.generate(view)
        view=self.preview(raw=[source]);self.confirmed=view
        fake=replace(view)
        with self.assertRaisesRegex(ValueError,"preview_invalid"):self.generate(fake)
        view=self.preview(raw=[source]);self.confirmed=view
        with self.assertRaisesRegex(ValueError,"preview_stale"):self.generate(view,"不同的输入")
        view=self.preview(raw=[source]);self.confirmed=view;self.tick+=121
        with self.assertRaisesRegex(ValueError,"not_authorized"):self.generate(view)
        self.assertEqual(self.calls,[]);self.assertEqual(self.budget.status()["used"],0)

    def test_revision_or_review_revocation_before_debit(self):
        source,g,p=self.core()
        view=self.preview(core=True);self.confirmed=view
        self.life.set_policy(g,importance="normal",proactive=False,allowed=True)
        with self.assertRaisesRegex(ValueError,"stale_component_context"):self.generate(view)
        self.assertEqual(self.calls,[]);self.assertEqual(self.budget.status()["used"],0)
        r,_=self.seed();view=self.preview(raw=[r]);self.confirmed=view
        self.grant=replace(self.grant,revision="grant-2")
        with self.assertRaisesRegex(ValueError,"not_authorized"):self.generate(view)
        self.assertEqual(self.budget.status()["used"],0)

    def test_after_debit_before_post_withdraw_blocks_no_refund_or_retry(self):
        source,_=self.seed()
        provider_calls=[]
        def provider(host,path,body,event,guard):
            self.store.withdraw(uid(),"turn",source.operation,mode="normal")
            guard()
            provider_calls.append(body)
        self.adapter=self.history(provider=provider)
        v=self.preview(raw=[source]);self.confirmed=v
        with self.assertRaisesRegex(ValueError,"stale_component_context"):self.generate(v)
        self.assertEqual(provider_calls,[]);self.assertEqual(self.budget.status()["used"],1)
        self.assertFalse(any(r.operation==v.operation for r in self.store.references("user",mode="normal")[1]))
        with self.assertRaisesRegex(ValueError,"already_spent"):self.run_cloud(op=v.operation)
        self.assertEqual(self.budget.status()["used"],1)

    def test_post_result_revoke_grant_approval_or_offline_denies_commit(self):
        source,_=self.seed()
        hooks=[lambda:setattr(self,"confirmed",None),lambda:setattr(self,"grant",replace(self.grant,revision="new")),
               lambda:setattr(self,"online",None)]
        for n,hook in enumerate(hooks):
            self.online=False
            view=self.preview(raw=[source]);self.confirmed=view
            def after(event,hook=hook):hook()
            self.hook=after
            with self.assertRaises(ValueError):self.generate(view)
            self.assertEqual(self.budget.status()["used"],n+1)
            self.assertFalse(any(r.operation==view.operation for r in self.store.references("assistant",mode="normal")[1]))
        self.assertEqual(len(self.calls),3)

    def test_old_spent_and_sixteen_cap_same_ledger(self):
        source,_=self.seed()
        for i in range(15):self.budget.debit("proactive:old"+str(i),self.model,self.host,self.route)
        view=self.preview(raw=[source]);self.confirmed=view
        self.assertEqual(view.daily_used,15);self.generate(view)
        self.assertEqual(self.budget.status()["used"],16)
        self.adapter=self.history()
        with self.assertRaisesRegex(ValueError,"quota_exhausted"):self.preview(raw=[source])
        self.assertEqual(len(self.calls),1)

    def test_existing_successor_exact_route_only_and_post_guard_once(self):
        source,_=self.seed();p=self.root/"successor"
        DailyQQCloudBudget.initialize(p,self.owner,"qwen3.8-flash",self.workspace,16)
        self.budget=DailyQQCloudBudget(p,self.owner,self.clock)
        self.grant=replace(self.grant,route=("qwen3.8-flash",self.host,self.route))
        self.adapter=self.history()
        view=self.preview(raw=[source]);self.confirmed=view
        self.generate(view)
        request=self.calls[-1][2]
        self.assertEqual(request["model"],"qwen3.8-flash")
        self.assertEqual(request["max_completion_tokens"],128)
        self.assertNotIn("max_tokens",request)
        view=self.preview(raw=[source]);self.confirmed=view;self.twice=True
        with self.assertRaisesRegex(ValueError,"duplicate_transport"):self.generate(view)
        self.assertEqual(self.budget.status()["used"],2)
        self.assertEqual(len(self.calls),1)


    def test_actual_fake_http_guard_at_wire_and_exact_preview(self):
        from tests.test_web_component_persistent_qq249 import FakeHTTP
        wire=FakeHTTP("synthetic-262");self.addCleanup(wire.stop)
        def provider(host,path,body,event,guard):
            self.assertEqual((host,path),(self.host,self.route))
            guard()
            status,_,result=wire.request("POST","/fixture-cloud",{"Content-Type":"application/json"},json.loads(body))
            self.assertEqual(status,200)
            return json.dumps(result,ensure_ascii=False).encode()
        self.adapter=self.history(provider=provider)
        r,_=self.seed();view=self.preview(raw=[r]);self.confirmed=view
        self.assertFalse(wire.cloud)
        report=self.generate(view)
        self.assertEqual(len(wire.cloud),1)
        self.assertIn(view.groups[0].exact_line,wire.cloud[0]["messages"][0]["content"])
        self.assertEqual(self.store.read(report["answer"],mode="normal"),"はい。｜合成云端回复。")
        self.assertEqual(self.budget.status()["used"],1)

    def test_source_withdrawn_after_post_before_commit_no_answer(self):
        r,_=self.seed();view=self.preview(raw=[r]);self.confirmed=view
        def after(event):self.store.withdraw(uid(),"turn",r.operation,mode="normal")
        self.hook=after
        with self.assertRaisesRegex(ValueError,"stale_component_context"):self.generate(view)
        self.assertEqual(len(self.calls),1);self.assertEqual(self.budget.status()["used"],1)
        self.assertFalse(any(x.operation==view.operation for x in self.store.references("user",mode="normal")[1]))
        with self.assertRaisesRegex(ValueError,"already_spent"):self.run_cloud(op=view.operation)
        self.assertEqual(len(self.calls),1)
