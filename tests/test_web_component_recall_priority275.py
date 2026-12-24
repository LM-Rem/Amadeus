"""Synthetic authoritative recall evidence priority vs old half-room packing."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from uuid import uuid4

from amadeus import web_live_context as live
from amadeus.web_component_evidence_reply import BASE,_recorded_fields
from amadeus.web_component_recall_priority import (
    rank_hybrid,rank_lexical,pack_primary,recall_memory_limit,SEMANTIC_GUARD,AMBIGUOUS_GUARD)
from amadeus.web_memory_component_store import ComponentStore
from amadeus.web_memory_semantic import HybridRecall,SemanticCandidate
from amadeus.web_memory_window import TokenBudget

TARGET="紫色温度探头的登记代号是 QV-712。"
NEAR_A="赤い温度プローブの登録番号は XR-018 です。"
NEAR_B="紫色温度控制器的台账代号是 AG-109。"
QUESTIONS=(
    ("中文直接","之前紫色温度探头的登记代号是什么？",("紫色温度探头",),True),
    ("中文同义","夜间测温的紫色探针代号是什么？",("紫色探针",),False),
    ("日文改写","紫色の温度プローブの登録番号は何だった？",("紫色の温度プローブ",),False),
)
def uid():return str(uuid4())

def baseline(prompt):
    lines,_=live._compose_persona_header(live.DEFAULT_PERSONA,prompt,has_context=True)
    return "\n".join([*lines,BASE,live._JSON_SPEC,"本次只检索了部分普通记录，未命中不能据此断言不存在。"])


class Priority(TestCase):
    def setUp(self):
        root=Path(self.enterContext(TemporaryDirectory())).resolve()
        self.s=ComponentStore.initialize(root/"native.db",root/"floor.db",pair=uid(),node="pc")
        self.addCleanup(self.s.close)
        self.target=self.seed(TARGET);self.a=self.seed(NEAR_A);self.b=self.seed(NEAR_B)
        self.budget=TokenBudget("synthetic-priority")
        self.roles=("user","agenda")

    def seed(self,text):
        u,_=self.s.append_turn(uid(),text,"はい。｜知道了。",context=self.s.freeze((),mode="normal"),mode="normal")
        return u
    def current(self):return self.s.stats(mode="normal")["revision"]

    def hybrid(self,literal=False):
        # Adversarial source order from lexical-weighted RRF: distractors first.
        # Scores are deterministic fixture data, not real embedding accuracy.
        lex=(self.target,self.a) if literal else (self.a,self.b)
        refs=(self.a,self.b,self.target) if not literal else (self.target,self.a,self.b)
        cand=(SemanticCandidate(self.target,.88),SemanticCandidate(self.b,.86),SemanticCandidate(self.a,.84))
        return HybridRecall(self.current(),refs,lex,cand,tuple(r for r in refs if r not in lex),
                            True,3,"candidate_ambiguous")
    def ranked(self,hit,queries):
        return rank_hybrid(self.s,hit,queries=queries,roles=self.roles,allowed=True)

    def pack(self,ranked,prompt,*,ambiguous=True,transform=None):
        return pack_primary(self.s,ranked,budget=self.budget,baseline=baseline(prompt),prompt=prompt,
                            revision=self.current(),roles=self.roles,allowed=True,semantic=True,ambiguous=ambiguous,
                            transform=transform)
    def old(self,hit,prompt):
        # Reproduce old #218 candidate loop (no prior core/work rows, hence
        # this gives the old strategy its best case).
        fixed=base=baseline(prompt)+("\n语义候选只表示相关度，不证明与当前问题是同一事实。核对原话中的实际主体、时间、否定含义和所问对象；"
            "若原话没有明确提供所需事实、含义歧义或对象不相符，必须坦白没有可靠依据，不要猜测或改写成已确认的记忆。"
            "\n多个语义候选可能很接近；不得凭排序或相似度直接断定其中任何一条，请逐条核对原文。")
        def left(system):return self.budget.remaining(({"role":"system","content":system},{"role":"user","content":prompt}))
        cap=min(700,left(fixed)//2);picked=[]
        for ref in hit.refs:
            c=self.s.describe(ref,mode="normal")
            obj={"kind":"语义相关候选（尚未证实与问题相关）" if ref in hit.semantic_only else "检索到的原文",
                 "role":ref.kind,"quote":c.text,**_recorded_fields(c)}
            trial=fixed+"\n"+json.dumps(obj,ensure_ascii=False,separators=(",",":"))
            if left(base)-left(trial)>cap or not left(trial):continue
            picked.append(ref);fixed=trial
        return tuple(picked),fixed,cap

    def test_multilingual_near_neighbors_rank_and_actual_budget_contrast(self):
        for label,prompt,queries,literal in QUESTIONS:
            with self.subTest(label=label):
                hit=self.hybrid(literal);rank=self.ranked(hit,queries)
                self.assertEqual(rank[0].ref,self.target)
                self.assertEqual(rank[0].literal,literal)
                self.assertEqual(rank[0].semantic_only,not literal)
                old,old_system,old_cap=self.old(hit,prompt)
                planned=self.pack(rank,prompt)
                self.assertIn(self.target,planned.refs,(label,old_cap,planned.memory_limit,planned.blocked))
                self.assertIn(TARGET,planned.system)
                self.assertIn(SEMANTIC_GUARD,planned.system)
                self.assertIn(AMBIGUOUS_GUARD,planned.system)
                self.assertTrue(planned.system.startswith(baseline(prompt)))
                row=planned.rows[0][0]
                self.assertEqual(row["quote"],TARGET)
                self.assertEqual(row["role"],"user")
                self.assertIn("记录日期（非事件发生日期）",row)
                self.assertGreater(self.budget.headroom(({"role":"system","content":planned.system},{"role":"user","content":prompt})),0)
                self.assertLessEqual(planned.cost,700)
                if not literal:
                    self.assertNotIn(self.target,old)
                    self.assertGreater(planned.memory_limit,old_cap)

    def test_independent_literal_and_semantic_top_both_priority(self):
        # Highest literal candidate for a specific query disagrees with vector
        # rank one. Include both if possible and label semantic-only.
        hit=HybridRecall(self.current(),(self.b,self.a,self.target),(self.b,),
            (SemanticCandidate(self.target,.87),SemanticCandidate(self.a,.85),SemanticCandidate(self.b,.84)),
            (self.a,self.target),True,3,"candidate_ambiguous")
        rank=self.ranked(hit,("紫色温度控制器",))
        self.assertEqual(tuple(x.ref for x in rank[:2]),(self.b,self.target))
        self.assertFalse(rank[0].semantic_only);self.assertTrue(rank[1].semantic_only)
        self.assertTrue(rank[0].literal)
        # Larger available room from a short *synthetic* persona can admit
        # both; never turn similarity into certainty.
        report=pack_primary(self.s,rank,budget=self.budget,baseline="固定人格规则：原话是历史资料。",
            prompt="请核对紫色温度控制器。",revision=self.current(),roles=self.roles,allowed=True,
            semantic=True,ambiguous=True)
        self.assertEqual(report.refs,(self.b,self.target))
        self.assertEqual(tuple(x[2] for x in report.rows),("raw","semantic_candidate"))

    def test_long_input_or_primary_never_substitute_short_weak_neighbor(self):
        huge=self.seed("详细旧观察："+("温度原始长记录未改变。"*100))
        hit=HybridRecall(self.current(),(self.a,huge),(self.a,),
            (SemanticCandidate(huge,.95),SemanticCandidate(self.a,.89)),(huge,),True,2,"candidate_ambiguous")
        ranked=self.ranked(hit,("未知温度观察",))
        self.assertEqual(ranked[0].ref,huge)
        prompt="请核对先前那项观察，不要遗漏原来的含义。"+"x"*200
        report=self.pack(ranked,prompt)
        self.assertTrue(report.blocked)
        self.assertEqual(report.refs,())
        self.assertNotIn(NEAR_A,report.system)
        self.assertIn("证据不足就坦白",report.system)
        with self.assertRaisesRegex(ValueError,"local_context_budget"):
            self.pack(ranked,"温"*2000)

    def test_qq_budget_transform_and_hard_cap_no_input_truncation(self):
        prompt="以前紫色温度探头的记录代号？"
        rank=self.ranked(self.hybrid(True),("紫色温度探头",))
        hint="\n附加输出要求仅文字/表情包，不重新生成。"
        planned=self.pack(rank,prompt,transform=lambda system:system+hint)
        actual=({"role":"system","content":planned.system+hint},{"role":"user","content":prompt})
        self.assertGreater(self.budget.headroom(actual),0)
        self.assertEqual(actual[-1]["content"],prompt)
        self.assertLessEqual(planned.memory_limit,700)
        self.assertEqual(recall_memory_limit(300,concrete=False),150)
        self.assertEqual(recall_memory_limit(300,concrete=True),299)

    def test_withdrawal_and_revision_invalidates_before_priority_and_after_commit(self):
        hit=self.hybrid(False);rank=self.ranked(hit,("紫色の温度プローブ",))
        plan=self.pack(rank,QUESTIONS[2][1])
        self.assertIn(self.target,plan.refs)
        u,a=self.s.append_turn(uid(),"核对记录。","はい。｜回执。",context=self.s.freeze(plan.refs,mode="normal",revision=plan.revision),mode="normal")
        self.s.withdraw(uid(),"turn",self.target.operation,mode="normal")
        self.assertEqual(self.s.status(a,mode="normal"),"invalid")
        self.assertEqual(self.s.status(u,mode="normal"),"eligible")
        with self.assertRaisesRegex(ValueError,"stale_recall_priority"):
            self.ranked(hit,("紫色の温度プローブ",))
        fresh=HybridRecall(self.current(),(self.a,self.b),(self.a,self.b),
            (SemanticCandidate(self.a,.85),SemanticCandidate(self.b,.84)),(),True,2,"candidate_ambiguous")
        report=self.pack(self.ranked(fresh,("紫色の温度プローブ",)),QUESTIONS[2][1])
        self.assertNotIn(TARGET,report.system)
        self.assertNotIn(self.target,report.refs)

    def test_lexical_only_direct_ref_role_authority(self):
        ranked=rank_lexical(self.s,(self.target,self.b),queries=("紫色温度探头",),roles=self.roles,
                            revision=self.current(),allowed=True)
        self.assertTrue(ranked[0].literal)
        self.assertFalse(ranked[0].semantic_only)
        result=pack_primary(self.s,ranked,budget=self.budget,baseline=baseline("直接核对"),prompt="直接核对",
            revision=self.current(),roles=self.roles,allowed=True,semantic=False,ambiguous=False)
        self.assertIn(TARGET,result.system)
        self.assertNotIn(SEMANTIC_GUARD,result.system)
        with self.assertRaises(ValueError):
            rank_lexical(self.s,(self.target,),queries=("探头",),roles=("assistant",),revision=self.current(),allowed=True)


class ActualRuntime(TestCase):
    def test_actual_s5_synthetic_embedding_same_retrieval_rank_budget_and_prompt(self):
        from contextlib import nullcontext
        from amadeus.web_amf2_runtime import LocalAccess
        from amadeus.web_component_evidence_reply import ComponentEvidenceReply
        from amadeus.web_component_lifetime import ComponentLifetime
        from amadeus.web_component_multilingual_semantic import PersistentSemanticMemory
        from amadeus.web_memory_component_index import ComponentMemoryIndex
        from tests import test_web_component_multilingual_semantic265 as fixture
        root=Path(self.enterContext(TemporaryDirectory())).resolve()
        store=ComponentStore.initialize(root/"native",root/"floor",pair=uid(),node="pc")
        self.addCleanup(store.close)
        ix=ComponentMemoryIndex.initialize(root/"lex",store);self.addCleanup(ix.close)
        wire=fixture.Wire();self.addCleanup(wire.stop)
        def seed(text):
            return store.append_turn(uid(),text,"はい。｜清楚了。",context=store.freeze((),mode="normal"),mode="normal")[0]
        gold=seed(fixture.GOLD);seed(fixture.OTHER)
        seed("以前の銀色の観測メモの登録名は樹皮五号だった。")
        seed(fixture.DISTRACTOR)
        for n in range(16):seed("与提问不相关的合成记录"+str(n))
        sem=PersistentSemanticMemory(root/"semantic.db",store,ix,wire.config(),allow_create=True)
        self.addCleanup(sem.close);access=LocalAccess("pc",nullcontext)
        for _ in range(20):
            st=sem.build_step(access)
            if st["complete"]:break
        self.assertTrue(st["complete"])
        class Model:
            model="synthetic-priority-runtime"
            def __init__(self):self.calls=[]
            def ready(self):return True
            def generate(self,ctx,prompt,cancel):
                self.calls.append(ctx)
                if "紫金钥匙" in prompt:return "確認できない。｜目前没有可靠记录。"
                return "はい。｜合成回答。"
        model=Model();run=ComponentEvidenceReply(store,model,index=ix,lifetime=ComponentLifetime(store),enabled=True)
        run.bind_semantic(sem,automatic=True)
        calls=[];orig=sem.retrieve
        def observe(*args,**kwargs):
            hit=orig(*args,**kwargs)
            calls.append({"rank":next((n for n,c in enumerate(hit.semantic_candidates,1) if c.ref==gold),None),
                "selected":gold in hit.refs,"lexical":gold in hit.lexical_refs})
            return hit
        sem.retrieve=observe
        for prompt in (fixture.PARA,fixture.JA):
            with self.subTest(prompt=prompt):
                before=len(calls)
                out=run.generate(access,op_id=uid(),prompt=prompt)
                self.assertEqual(len(calls),before+1) # same actual retrieval only
                self.assertIsNotNone(calls[-1]["rank"])
                self.assertTrue(calls[-1]["selected"])
                self.assertIn(fixture.GOLD,model.calls[-1].system_prompt)
                self.assertIn(gold,store.describe(out["answer"],mode="normal").parents)
                self.assertGreaterEqual(out["recallPriority"]["primaryAdmitted"],1)
                self.assertLessEqual(out["recallPriority"]["rawAdmitted"],5)
                self.assertGreater(run.budget.headroom(({"role":"system","content":model.calls[-1].system_prompt},
                    *model.calls[-1].history_messages,{"role":"user","content":prompt})),0)
        negative=run.generate(access,op_id=uid(),prompt="你还记得上次紫金钥匙的编号吗？")
        self.assertNotIn(fixture.GOLD,model.calls[-1].system_prompt)
        self.assertNotIn(gold,store.describe(negative["answer"],mode="normal").parents)
        self.assertIn("没有可靠记录",run.answer(access,negative["answer"]))
        count=len(calls)
        out=run.generate(access,op_id=uid(),prompt="こんにちは！")
        self.assertEqual(len(calls),count)
        self.assertNotIn("recallPriority",out)
        store.withdraw(uid(),"turn",gold.operation,mode="normal")
        out=run.generate(access,op_id=uid(),prompt=fixture.JA)
        self.assertNotIn(fixture.GOLD,model.calls[-1].system_prompt)
        self.assertNotIn(gold,store.describe(out["answer"],mode="normal").parents)
