"""Verified native s5 answer edges and long-running continuity. No real model or user data."""
from contextlib import nullcontext
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from uuid import uuid4

from amadeus.web_amf2_runtime import LocalAccess
from amadeus.web_component_evidence_reply import ComponentEvidenceReply
from amadeus.web_memory_component_store import ComponentStore
from amadeus.web_memory_window import TokenBudget
from research.clients.web_amf2_runtime213 import SyntheticLocal


def op():return str(uuid4())


class Fixture(SyntheticLocal):
    def __init__(self):self.calls=[];self.hook=None
    def generate(self,ctx,prompt,cancel):
        self.calls.append(ctx)
        if self.hook:self.hook()
        if "贴纸" in ctx.system_prompt and "拼图" in ctx.system_prompt:return "そう。｜贴纸和拼图。"
        return "分かった。｜明白了。"


class Replies(TestCase):
    def setUp(self):
        root=Path(self.enterContext(TemporaryDirectory()));pid=op()
        self.a=ComponentStore.initialize(root/"a",root/"floor-a",pair=pid,node="pc")
        self.b=ComponentStore.initialize(root/"b",root/"floor-b",pair=pid,node="cloud")
        self.addCleanup(self.a.close);self.addCleanup(self.b.close)
        self.model=Fixture();self.r=ComponentEvidenceReply(self.a,self.model,enabled=True)
        self.access=LocalAccess("pc",nullcontext)
    def seed(self,text):
        return self.a.append_turn(op(),text,"はい。｜好的。",context=self.a.freeze([],mode="normal"),mode="normal")
    def ask(self,text,**kw):
        return self.r.generate(self.access,op_id=op(),prompt=text,**kw)
    def sync(self):
        while diff:=self.a.export(self.b.stats(mode="normal")["received"],mode="normal"):
            self.b.ingest(diff,authenticated_peer="pc",mode="normal")

    def test_real_105_turn_loop_preserves_each_prior_turn_then_reverse_revoke(self):
        rows=[]
        for i in range(105):
            r=self.ask("Synthetic turn "+str(i))
            ctx=self.model.calls[-1]
            self.assertTrue(self.r.answer(self.access,r["answer"]))
            self.assertIn("北京时间",ctx.system_prompt)
            if rows:
                self.assertEqual(ctx.history_messages[-2]["content"],"Synthetic turn "+str(i-1))
                self.assertIn(rows[-1]["answer"],self.a.describe(r["answer"],mode="normal").parents)
            self.assertEqual(len(ctx.history_messages),2*r["recent"]);rows.append(r)
        end=rows[-1];self.sync();self.assertTrue(self.b.read(end["answer"],mode="normal"))
        self.a.withdraw(op(),"turn",rows[0]["user"].operation,mode="normal");self.sync()
        for db in [self.a,self.b]:
            self.assertEqual(db.status(end["answer"],mode="normal"),"invalid")
            self.assertEqual(db.read(end["user"],mode="normal"),"Synthetic turn 104")
        later=self.ask("Fresh after withdrawal")
        self.assertEqual(later["recent"],0);self.assertTrue(self.r.answer(self.access,later["answer"]))

    def test_actual_eviction_plus_approved_core_raw_and_recent_share_declared_edges(self):
        born=self.seed("决定：把贴纸粘在蓝盒。")
        self.ask("建立实际入窗。",recent=[born])
        ev=self.ask("不再带上一轮。",recent=[])
        self.assertEqual(ev["window"],"ok")
        work,=ev["workingCreated"]
        self.assertNotIn("贴纸",self.a.read(work,mode="normal"))
        raw=self.seed("工具放在第四格。")
        favor=self.seed("我一直喜欢拼图。")
        p=self.r.cognition.after_commit(*favor,stream="pc",allowed=True)[0]["proposal"]
        grant=self.r.cognition.review(p,decision="approve",allowed=True)
        fresh=self.seed("看看新的示范。")
        result=self.ask("现在回忆。",recent=[fresh],retrieved=[raw[0]])
        ctx=self.model.calls[-1]
        self.assertEqual(set(result["groups"]),{"raw","core","work"})
        self.assertEqual(ctx.history_messages[-2]["content"],"看看新的示范。")
        self.assertIn("第四格",ctx.system_prompt);self.assertIn("贴纸",self.r.answer(self.access,result["answer"]))
        parents=set(self.a.describe(result["answer"],mode="normal").parents)
        self.assertEqual(parents,{result["user"],born[0],work,raw[0],favor[0],grant,*fresh})
        self.sync();self.assertTrue(self.b.read(result["answer"],mode="normal"))
        self.r.cognition.revoke_grant(grant,allowed=True);self.sync()
        for db in (self.a,self.b):
            with self.assertRaises(ValueError):db.read(result["answer"],mode="normal")
            self.assertEqual(db.read(result["user"],mode="normal"),"现在回忆。")
            self.assertTrue(db.read(work,mode="normal"))

    def test_no_forged_summary_or_grant_wrong_lane_and_racing_withdrawal(self):
        u,a=self.seed("决定：退回旧提案。")
        fake=self.a.append_derived("summary",op(),"伪造总结",context=self.a.freeze([u],mode="normal"),mode="normal")
        with self.assertRaisesRegex(ValueError,"unproven"):self.ask("伪证据",working=[fake])
        with self.assertRaises(ValueError):self.ask("伪授权",grants=[fake])
        self.assertFalse(self.model.calls)
        self.model.hook=lambda:self.a.withdraw(op(),"turn",u.operation,mode="normal")
        key=op()
        with self.assertRaisesRegex(ValueError,"stale"):
            self.r.generate(self.access,op_id=key,prompt="race",recent=[(u,a)])
        self.assertEqual(len(self.model.calls),1)
        self.assertFalse([r for r in self.a.references("user",mode="normal")[1] if r.operation==key])
        with self.assertRaisesRegex(ValueError,"ordinary"):
            self.r.generate(LocalAccess("web",nullcontext,"private"),op_id=op(),prompt="private")
        self.assertEqual(len(self.model.calls),1)


    def test_authoritative_keyword_old_original_and_bounded_nonexhaustive_miss(self):
        from uuid import UUID
        chosen=None
        for i in range(98):
            key=str(UUID(int=i+1));text="合成序号"+str(i)
            if i==0:text="合成白鸮放在四号架。"
            if i==97:text="末尾的蔷薇。"
            user,_=self.a.append_turn(key,text,"はい。｜好的。",context=self.a.freeze([],mode="normal"),mode="normal")
            if i==0:chosen=user
        yes=self.ask("查白鸮。",queries=["白鸮"],recent=[])
        self.assertEqual((yes["ragScanned"],yes["ragPartial"]),(96,True))
        self.assertIn("四号架",self.model.calls[-1].system_prompt)
        self.assertEqual(set(self.a.describe(yes["answer"],mode="normal").parents),{chosen,yes["user"]})
        no=self.ask("查蔷薇。",queries=["蔷薇"],recent=[])
        self.assertTrue(no["ragPartial"]);self.assertNotIn("raw",no["groups"])
        self.assertNotIn("末尾的蔷薇",self.model.calls[-1].system_prompt)
        with self.assertRaisesRegex(ValueError,"invalid_memory_query"):self.ask("查找",queries=["x"])


    def test_native_lifetime_index_actual_generation_after_restart_and_policy_revocation(self):
        from amadeus.web_component_lifetime import ComponentLifetime
        from amadeus.web_memory_component_index import ComponentMemoryIndex
        idx=ComponentMemoryIndex.initialize(self.a.path.parent/"integrated.idx",self.a);self.addCleanup(idx.close)
        life=ComponentLifetime(self.a)
        self.r=ComponentEvidenceReply(self.a,self.model,index=idx,lifetime=life,enabled=True)
        orig=self.seed("决定：把贴纸贴在盒上。")
        self.ask("继续。",recent=[orig]);left=self.ask("离开该话题。",recent=[])
        self.assertEqual(left["window"],"ok");work,=left["workingCreated"]
        fav=self.seed("我一直喜欢拼图。")
        p=self.r.cognition.after_commit(*fav,stream="pc",allowed=True)[0]["proposal"]
        grant=self.r.cognition.review(p,decision="approve",allowed=True)
        policy=life.set_policy(grant,importance="important",allowed=True)
        raw=self.seed("扳手放在第四格。")
        self.r=ComponentEvidenceReply(self.a,self.model,index=idx,lifetime=ComponentLifetime(self.a),enabled=True)
        result=self.ask("回顾。",queries=["扳手"],recent=[])
        self.assertEqual(set(result["groups"]),{"work","core","raw"})
        self.assertTrue(result["ragScanned"])
        self.assertIn("第四格",self.model.calls[-1].system_prompt)
        parents=set(self.a.describe(result["answer"],mode="normal").parents)
        self.assertTrue({raw[0],fav[0],grant,policy,work,orig[0],result["user"]}<=parents)
        self.sync();self.assertIn("贴纸",self.b.read(result["answer"],mode="normal"))
        life.set_policy(grant,importance="normal",allowed=True);self.sync()
        self.assertTrue(all(db.status(result["answer"],mode="normal")=="invalid" for db in (self.a,self.b)))
        self.assertTrue(all(db.status(result["user"],mode="normal")=="eligible" for db in (self.a,self.b)))

    def test_native_index_dispatch_rechecks_and_lifetime_side_effect_does_not_regenerate(self):
        from amadeus.web_component_lifetime import ComponentLifetime
        from amadeus.web_memory_component_index import ComponentMemoryIndex
        from unittest.mock import patch
        idx=ComponentMemoryIndex.initialize(self.a.path.parent/"aux.idx",self.a);self.addCleanup(idx.close)
        life=ComponentLifetime(self.a)
        self.r=ComponentEvidenceReply(self.a,self.model,index=idx,lifetime=life,enabled=True)
        self.seed("折纸架放在第三层。")
        with patch.object(self.r.cognition,"after_commit",side_effect=OSError("synthetic")),patch.object(life,"observe_window",side_effect=OSError("synthetic")):
            out=self.ask("哪里？",queries=["折纸架"])
        self.assertEqual((out["annotations"],out["window"]),("not_saved","window_not_saved"))
        self.assertEqual(len(self.model.calls),1);self.assertTrue(self.r.answer(self.access,out["answer"]))

    def equipped(self,*,auto=False,planner_enabled=True):
        from amadeus.web_amf2_planner import AMF2LocalPlanner
        from amadeus.web_component_lifetime import ComponentLifetime
        from amadeus.web_memory_component_index import ComponentMemoryIndex
        from tests.test_web_amf2_planner210 import Executor
        self.model.model="gemma-local";executor=Executor()
        planner=AMF2LocalPlanner(executor,self.model.model,enabled=planner_enabled)
        idx=ComponentMemoryIndex.initialize(self.a.path.parent/("plan-"+op()),self.a);self.addCleanup(idx.close)
        self.r=ComponentEvidenceReply(self.a,self.model,planner=planner,index=idx,lifetime=ComponentLifetime(self.a),
                                      auto_cognition=auto,enabled=True)
        return executor,planner,idx

    def test_model_plans_current_only_exact_source_approved_only_under_separate_host_setting(self):
        executor,_,_=self.equipped(auto=True)
        old=self.seed("蓝鸮扳手在第四格。")
        prompt="我一直喜欢拼图。"
        executor.raw={"queries":["蓝鸮扳手"],"remember":{"category":"preference","quote":prompt}}
        result=self.ask(prompt,recent=[])
        self.assertEqual(executor.calls,[("gemma-local",prompt)])
        self.assertIn("第四格",self.model.calls[-1].system_prompt)
        self.assertEqual(set(self.a.describe(result["answer"],mode="normal").parents),{old[0],result["user"]})
        self.assertEqual(result["annotations"],"approved")
        grant,=self.r.cognition.approved_refs(allowed=True)
        evidence=self.r.cognition.project_approved(grant,allowed=True)
        self.assertEqual((evidence["quote"],evidence["source"],evidence["role"],evidence["origin_channel"]),
                         (prompt,result["user"],"user","pc"))
        # A grant is not consent for proactive contacts, even when low-risk auto is on.
        quiet=self.r.lifetime.select("拼图",purpose="proactive",stream="pc",allowed=True,proactive_allowed=False,
                                     budget=self.r.budget,available_tokens=500)
        self.assertFalse(quiet["groups"] or quiet["content"] or quiet["refs"])
        with self.assertRaisesRegex(ValueError,"op_used"):
            self.r.generate(self.access,op_id=result["user"].operation,prompt=prompt)
        self.assertEqual(len(executor.calls),1)
        fresh,_,_=self.equipped(auto=False,planner_enabled=False)
        pending=self.ask("我长期喜欢阅读。",recent=[])
        self.assertFalse(fresh.calls);self.assertEqual(pending["annotations"],"review")
        p2=self.ask("我一直喜欢园艺。",queries=["扳手"],recent=[])
        self.assertFalse(fresh.calls);self.assertEqual(p2["annotations"],"review")
        self.assertEqual(self.r.cognition.approved_refs(allowed=True),(grant,))

    def test_only_genuine_departed_complete_summary_can_reach_model_and_its_native_parents(self):
        from amadeus.web_component_summary_plan import ComponentSummaryPlanner
        from amadeus.web_component_lifetime import ComponentLifetime
        life=ComponentLifetime(self.a);maker=ComponentSummaryPlanner(self.a)
        self.r=ComponentEvidenceReply(self.a,self.model,lifetime=life,enabled=True)
        born=self.seed("我不同意改动开关。")
        self.ask("先看看。",recent=[born]);shift=self.ask("另一件事。",recent=[])
        content={"items":[{"slot":0,"category":"decision","quote":"同意改动"}]}
        preview=maker.prepare([born[0]],stream="pc",budget=self.r.budget,allowed=True)
        maker.model_input(preview,allowed=True);standalone=maker.finish(preview,content,allowed=True)
        before=len(self.model.calls)
        with self.assertRaisesRegex(ValueError,"unproven_summary_departure"):
            self.ask("不能用孤立试验。",summary_refs=[standalone],recent=[])
        self.assertEqual(len(self.model.calls),before)
        j=maker.prepare_departures(life,shift["answer"],stream="pc",budget=self.r.budget,allowed=True)
        maker.model_input(j,allowed=True);linked=maker.finish(j,content,allowed=True)
        with self.assertRaisesRegex(ValueError,"unproven_summary_departure"):
            self.r.generate(LocalAccess("qq",nullcontext),op_id=op(),prompt="错频道",summary_refs=[linked])
        result=self.ask("接下来呢？",summary_refs=[linked],recent=[])
        self.assertEqual(result["groups"],("extract",));self.assertIn("我不同意改动开关。",self.model.calls[-1].system_prompt)
        want=maker.render(linked,allowed=True)["refs"]
        self.assertEqual(set(self.a.describe(result["answer"],mode="normal").parents),{result["user"],*want})
        self.sync();self.a.withdraw(op(),"summary",linked.operation,mode="normal");self.sync()
        self.assertTrue(all(db.status(result["answer"],mode="normal")=="invalid" for db in (self.a,self.b)))
        self.assertTrue(all(db.status(result["user"],mode="normal")=="eligible" for db in (self.a,self.b)))

    def test_vague_model_search_abstains_without_suppressing_chat_or_loading_archive(self):
        ex,_,idx=self.equipped()
        from unittest.mock import patch
        ex.raw={"queries":["?", "你好"],"remember":None}
        with patch.object(idx,"retrieve",side_effect=AssertionError("vague search must not read index")):
            out=self.ask("早上好。",recent=[])
        self.assertFalse(out["groups"] or out["ragScanned"])
        self.assertEqual(len(ex.calls),0);self.assertEqual(len(self.model.calls),1)  # #248 generic greeting skips even opt-in planner
        self.assertTrue(self.r.answer(self.access,out["answer"]))

    def test_lease_revocation_at_lookup_dispatch_or_commit_and_access_lost_inside_planning(self):
        from contextlib import contextmanager
        from unittest.mock import patch
        self.seed("大叶书签在上层。")
        e,p,idx=self.equipped()
        e.raw={"queries":["大叶书签"],"remember":None}
        base=idx.retrieve
        def revoke_during_lookup(*args,**kw):
            result=base(*args,**kw);p.clear();return result
        with patch.object(idx,"retrieve",side_effect=revoke_during_lookup):
            with self.assertRaisesRegex(ValueError,"stale_memory_plan"):self.ask("在哪？",recent=[])
        self.assertEqual((len(e.calls),len(self.model.calls)),(1,0))
        self.model.hook=p.clear
        key=op()
        with self.assertRaisesRegex(ValueError,"stale_memory_plan"):
            self.r.generate(self.access,op_id=key,prompt="再查。",recent=[])
        self.assertEqual((len(e.calls),len(self.model.calls)),(2,1))
        self.assertFalse(any(r.operation==key for r in self.a.references("user",mode="normal")[1]))
        ok=[True]
        @contextmanager
        def guard():
            if not ok[0]:raise ValueError("session_gone")
            yield
        self.access=LocalAccess("pc",guard);self.model.hook=None;e.dispatch=lambda:ok.__setitem__(0,False)
        with self.assertRaisesRegex(ValueError,"session_gone"):self.ask("最后查询。",recent=[])
        self.assertEqual((len(e.calls),len(self.model.calls)),(3,1))

    def test_budget_excludes_whole_source_no_stale_metadata_and_duplicate_no_regeneration(self):
        u,a=self.seed("长句"+"语"*1700)
        result=self.ask("你好",working=[],retrieved=[u],recent=[(u,a)])
        ctx=self.model.calls[-1]
        self.assertNotIn("长句",ctx.system_prompt);self.assertFalse(ctx.history_messages)
        self.assertEqual(self.a.describe(result["answer"],mode="normal").parents,(result["user"],))
        self.assertGreater(self.r.budget.remaining([{"role":"system","content":ctx.system_prompt},{"role":"user","content":"你好"}]),0)
        with self.assertRaisesRegex(ValueError,"op_used"):
            self.r.generate(self.access,op_id=result["user"].operation,prompt="你好")
        self.assertEqual(len(self.model.calls),1)
