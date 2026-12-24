"""#233 real fake-HTTP→runtime-context→native-commit cases, no real model."""
from contextlib import contextmanager
from datetime import datetime,timezone
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Lock
from unittest import TestCase
from uuid import uuid4

from amadeus.web_amf2_runtime import LocalAccess
from amadeus.web_component_evidence_reply import ComponentEvidenceReply
from amadeus.web_memory_component_store import ComponentStore,_new_add
from amadeus.web_memory_component_index import ComponentMemoryIndex
from amadeus.web_memory_semantic import LocalSemanticMemory,LoopbackEmbedding
from research.clients.web_amf2_runtime213 import SyntheticLocal
from tests.test_web_memory_semantic229 import Fake,MODEL,DIGEST,DIM,GOLD,OTHER,JAPANESE,PARAPHRASE,NEGATIVE,MISLEADING,AMBIGUOUS


def uid():return str(uuid4())


class ConservativeFixture(SyntheticLocal):
    """Synthetic answer oracle, not measured LLM compliance."""
    def __init__(self):self.calls=[];self.hook=None
    def generate(self,ctx,prompt,cancel):
        self.calls.append((ctx,prompt))
        if self.hook:self.hook()
        # Explicitly exercise answer vs abstention on real selected text.
        if GOLD in ctx.system_prompt and prompt in (JAPANESE,PARAPHRASE,"玄鸟标片"):
            return "第三の棚にある。｜在第三格。"
        return "確かな根拠がない。｜没有可靠依据。"


class SemanticContextTests(TestCase):
    def setUp(self):
        d=Path(self.enterContext(TemporaryDirectory(prefix="amadeus-semantic-context233-")));pair=uid()
        self.a=ComponentStore.initialize(d/"a",d/"a.floor",pair=pair,node="pc")
        self.b=ComponentStore.initialize(d/"b",d/"b.floor",pair=pair,node="cloud")
        self.addCleanup(self.a.close);self.addCleanup(self.b.close)
        self.idx=ComponentMemoryIndex.initialize(d/"index",self.a);self.addCleanup(self.idx.close)
        self.fake=Fake();self.addCleanup(self.fake.stop)
        self.guard_lock=Lock();self.allowed=True
        @contextmanager
        def guard():
            # Deliberately non-reentrant host gate; runtime must not acquire
            # the same guard again when invoking its trusted semantic overlay.
            if not self.guard_lock.acquire(timeout=2):raise ValueError("nested_guard_failed")
            try:
                if not self.allowed:raise ValueError("host_access_revoked")
                yield
            finally:self.guard_lock.release()
        self.access=LocalAccess("pc",guard)
        self.model=ConservativeFixture()
        self.semantic=LocalSemanticMemory(self.a,self.idx,
            LoopbackEmbedding(MODEL,DIGEST,DIM,port=self.fake.server.server_port),enabled=True)
        self.addCleanup(self.semantic.clear)
        self.r=ComponentEvidenceReply(self.a,self.model,index=self.idx,semantic=self.semantic,enabled=True)
        # Actual source time of an earlier genuine user component; midnight in
        # UTC+8 differs from UTC. It is a record date, not an event date.
        when=int(datetime(2024,12,31,16,30,tzinfo=timezone.utc).timestamp()*1000)
        self.gold=self.seed_historical_peer(GOLD,when);self.other=self.seed_historical_peer(OTHER,when-86400000)
        self.sync(self.b,self.a)
        for _ in range(8):
            if self.r.build_semantic(self.access,batch=2)["complete"]:break
        self.assertTrue(self.semantic.stats()["complete"])

    def seed_historical_peer(self,text,recorded_ms):
        # Only a test fixture uses the native immutable historic import constructor;
        # no actual historical user data and no runtime-facing time override.
        with self.b._tx(True) as (db,m):
            ref,e=_new_add(self.b.pair,self.b.node,m["head"]+1,"user",uid(),text,
                           recorded_ms=recorded_ms)
            self.b._admit(db,m,e);self.b._bump(db,m)
            return ref

    def sync(self,from_,to):
        after=to.stats(mode="normal")["received"]
        while diff:=from_.export(after,mode="normal"):
            after=to.ingest(diff,authenticated_peer=from_.node,mode="normal")

    def generate(self,q,*,opt=False,op=None):
        return self.r.generate(self.access,op_id=op or uid(),prompt=q,queries=[q],recent=[],
                               semantic_only_opt_in=opt)

    def evidence_rows(self,system):
        # Parse the actual assembled system prompt, rather than accepting any
        # substring in the persona, an untrusted quote, or a dead code path.
        rows=[];prefix=[]
        for line in system.splitlines():
            if line.startswith("{"):
                item=json.loads(line)
                if type(item) is dict and "quote" in item:rows.append(item)
            elif not rows:prefix.append(line)
        return rows,"\n".join(prefix)

    def assert_candidate(self,system,quote,date):
        rows,guard=self.evidence_rows(system)
        matches=[r for r in rows if r.get("quote")==quote]
        self.assertEqual(len(matches),1,rows)
        row=matches[0]
        self.assertEqual(row["kind"],"语义候选（需核对）")
        self.assertEqual(row["role"],"user")
        self.assertEqual(row["记录日期（非事件发生日期）"],date)
        self.assertEqual(row["来源节点"],"cloud")
        self.assertIn(row["记录时区"],("Asia/Shanghai","UTC+08:00"))
        # #275 made each row compact. The caution must still precede evidence
        # in the real trusted system instructions, not be supplied by a source.
        for requirement in ("语义候选只表示相关度","非已确认事实","主体、时间、否定和对象",
                            "证据不足就坦白","未列全不代表不存在"):
            self.assertIn(requirement,guard)
        self.assertEqual([r for r in rows if r.get("quote")==quote and r.get("kind")=="检索到的原文"],[])
        return row

    def test_real_context_candidate_date_dependency_and_default_no_calls(self):
        n=len(self.fake.posts)
        ordinary=self.generate(PARAPHRASE)
        self.assertFalse(ordinary["groups"]);self.assertNotIn("semanticState",ordinary)
        self.assertEqual(len(self.fake.posts),n)
        self.assertNotIn(GOLD,self.model.calls[-1][0].system_prompt)
        result=self.generate(JAPANESE,opt=True)
        self.assertEqual(result["groups"],("semantic_candidate",))
        self.assertEqual(result["semanticState"],"candidate")
        ctx=self.model.calls[-1][0].system_prompt
        row=self.assert_candidate(ctx,GOLD,"2025-01-01")
        self.assertEqual(self.evidence_rows(ctx)[0],[row])
        self.assertEqual(self.a.describe(result["answer"],mode="normal").parents,tuple(sorted([self.gold,result["user"]])))
        self.assertIn("第三格",self.r.answer(self.access,result["answer"]))
        # The actually committed direct source propagates across nodes and is
        # withdrawn, but the new independent user's question survives.
        self.sync(self.a,self.b)
        self.b.withdraw(uid(),"turn",self.gold.operation,mode="normal")
        self.sync(self.b,self.a)
        for s in (self.a,self.b):
            with self.assertRaisesRegex(ValueError,"component_source_unavailable"):
                s.read(result["answer"],mode="normal")
            self.assertEqual(s.read(result["user"],mode="normal"),JAPANESE)
        self.assertNotIn("semantic_candidate",self.generate(JAPANESE,opt=True)["groups"])

    def test_exact_word_is_not_relabelled_as_semantic_and_date_is_record_date(self):
        result=self.generate("玄鸟标片",opt=True)
        self.assertEqual(result["groups"],("raw",))
        self.assertEqual(result["semanticCandidateCount"],0)
        p=self.model.calls[-1][0].system_prompt
        rows,_=self.evidence_rows(p)
        self.assertEqual(len(rows),1,rows)
        self.assertEqual(rows[0]["kind"],"检索到的原文")
        self.assertEqual(rows[0]["quote"],GOLD)
        self.assertEqual(rows[0]["role"],"user")
        self.assertEqual(rows[0]["来源节点"],"cloud")
        self.assertEqual(rows[0]["记录日期（非事件发生日期）"],"2025-01-01")
        self.assertIn(rows[0]["记录时区"],("Asia/Shanghai","UTC+08:00"))
        # A semantic warning may accompany a hybrid lexical hit, but the row
        # itself must not be relabelled or duplicated as a semantic candidate.
        self.assertEqual(self.a.describe(result["answer"],mode="normal").parents,tuple(sorted([self.gold,result["user"]])))

    def test_false_neighbour_and_ambiguous_abstention(self):
        # The fixture intentionally assigns misleading and correct query the
        # same vector. The source remains related-only; actual model quality
        # not proved merely because this explicitly programmed oracle abstains.
        bad=self.generate(MISLEADING,opt=True)
        self.assertEqual(bad["groups"],("semantic_candidate",))
        self.assert_candidate(self.model.calls[-1][0].system_prompt,GOLD,"2025-01-01")
        self.assertEqual(self.a.describe(bad["answer"],mode="normal").parents,tuple(sorted([self.gold,bad["user"]])))
        self.assertIn("没有可靠依据",self.r.answer(self.access,bad["answer"]))
        for q in (NEGATIVE,AMBIGUOUS):
            r=self.generate(q,opt=True)
            self.assertNotIn("semantic_candidate",r["groups"])
            # No unsupported source was admitted, rather than only abstaining
            # because the deterministic test oracle was told to do so.
            self.assertEqual(self.evidence_rows(self.model.calls[-1][0].system_prompt)[0],[])
            self.assertIn("没有可靠依据",self.r.answer(self.access,r["answer"]))
            self.assertEqual(self.a.describe(r["answer"],mode="normal").parents,(r["user"],))

    def test_withdraw_between_model_input_and_commit_cannot_write(self):
        def withdraw():
            self.b.withdraw(uid(),"turn",self.gold.operation,mode="normal")
            self.sync(self.b,self.a)
        self.model.hook=withdraw;op=uid()
        local_head=self.a.stats(mode="normal")["head"]
        with self.assertRaisesRegex(ValueError,"stale_component_context"):
            self.generate(PARAPHRASE,opt=True,op=op)
        self.assert_candidate(self.model.calls[-1][0].system_prompt,GOLD,"2025-01-01")
        for kind in ("user","assistant"):
            self.assertNotIn(op,{ref.operation for ref in self.a.references(kind,mode="normal")[1]})
        # Even invalid/hidden projection rows are forbidden: a stale reply
        # must not append a locally originated event at all.
        with self.a._tx() as (db,m):
            self.assertEqual(m["head"],local_head)
            self.assertIsNone(db.execute("SELECT 1 FROM components WHERE op=?",(op,)).fetchone())
        self.model.hook=None
        self.assertNotIn("semantic_candidate",self.generate(PARAPHRASE,opt=True)["groups"])

    def test_fallback_scope_clear_and_no_request_without_permission(self):
        self.fake.fail_embed=True
        r=self.generate("玄鸟标片",opt=True)
        self.assertEqual(r["groups"],("raw",));self.assertEqual(r["semanticState"],"local_unavailable")
        self.fake.fail_embed=False
        for _ in range(8):
            if self.r.build_semantic(self.access,batch=2)["complete"]:break
        self.assertGreater(self.semantic.stats()["vectors"],0)
        self.r.clear();self.assertEqual(self.semantic.stats()["vectors"],0)
        self.allowed=False;n=len(self.fake.posts)
        with self.assertRaisesRegex(ValueError,"host_access_revoked"):
            self.generate(PARAPHRASE,opt=True)
        self.assertEqual(len(self.fake.posts),n)

    def test_negative_original_statement_is_not_positive_fact(self):
        text="蓝色印记并没有放在第四格。"; query="青い印は四段目にありますか"
        self.fake.vectors[text]=[0,0,1,0,0,0,0,0]
        self.fake.vectors[query]=[0,0,1,0,0,0,0,0]
        src=self.seed_historical_peer(text,1735689600000)
        self.sync(self.b,self.a)
        for _ in range(8):
            if self.r.build_semantic(self.access,batch=2)["complete"]:break
        result=self.generate(query,opt=True)
        p=self.model.calls[-1][0].system_prompt
        self.assert_candidate(p,text,"2025-01-01")
        self.assertNotIn("蓝色印记放在第四格。",[row.get("quote") for row in self.evidence_rows(p)[0]])
        self.assertEqual(result["groups"],("semantic_candidate",))
        self.assertIn("没有可靠依据",self.r.answer(self.access,result["answer"]))
        self.assertIn(src,self.a.describe(result["answer"],mode="normal").parents)
