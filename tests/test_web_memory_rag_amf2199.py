"""Synthetic native s3/s4 retrieval, true SQLite commit, exchange, withdraw and replay."""
from dataclasses import replace
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from uuid import uuid4

from amadeus import web_chat_withdrawal as v2, web_provider_service as v1
from amadeus.web_memory_rag_amf2 import AMF2MemoryRAG
from amadeus.web_live_context import query_memory_evidence
from research.clients.web_amf2_migration145 import create_fixture,migrate_fixture,open_migrated


def op():return str(uuid4())


class NativeRAG(unittest.TestCase):
    def setUp(self):
        self.root=Path(self.enterContext(TemporaryDirectory()))
        self.a=v2.init_candidate(self.root/"a","cloud");self.addCleanup(self.a.stop)
        self.b=v2.init_candidate(self.root/"b","pc");self.addCleanup(self.b.stop)
        self.clock=700.
        self.rag=AMF2MemoryRAG(self.a,clock=lambda:self.clock)

    @staticmethod
    def write(p,prompt,answer="ええ。｜独立合成答复。",depth=0,agenda=0):
        k=op();p.finish(p.prepare(prompt,max_turns=depth,max_agenda=agenda),k,answer);return k

    def search(self,*qs,**kw):return self.rag.search(qs,mode="normal",**kw)
    def prep(self,r,text="请回顾实验。",**kw):return self.rag.prepare(r,text,mode="normal",**kw)
    def sync(self):
        self.a.store.ingest(self.b.store.export(self.a.store.received()))
        self.b.store.ingest(self.a.store.export(self.b.store.received()))

    def test_old_quote_true_commit_is_exact_and_cascades_on_two_peers(self):
        orig=self.write(self.a,"原始白板写的是：备用探针在二号抽屉。","いいえ。｜这句模型猜测不应传给本地生成。")
        unrelated=self.write(self.a,"不相关的实验，不能进提示")
        self.sync()
        report=self.search("备用探针")
        h,=report.hits
        self.assertEqual(h.op_id,orig)
        job=self.prep(replace(report,hits=(replace(h,quote="伪造正文"),)))
        self.assertEqual(job.context.input_turns,(orig,))
        self.assertEqual(job.context.input_versions,())
        for bad in ("模型猜测","不相关的实验","伪造正文","当前有效日程：暂无。"):
            self.assertNotIn(bad,job.context.system_prompt)
        self.assertIn("备用探针在二号抽屉",job.context.system_prompt)
        self.assertEqual(job.source_versions[0][1:3],("cloud",orig))
        child=op()
        # Forging the returned context does not change the backend-held native job.
        self.rag.finish(replace(job,context=replace(job.context,input_turns=())),child,"ええ。｜合成推导回答。")
        self.sync()
        ev={e["op_id"]:e for e in self.a.store.export(0)};self.assertEqual(ev[child]["body"]["history"],[orig])
        old_packet=list(ev.values())
        self.b.withdraw(op(),orig)
        self.sync()
        self.b.store.ingest(old_packet);self.a.rebuild_checked();self.b.rebuild_checked()
        for p in (self.a,self.b):
            view=query_memory_evidence(p)["turns"]
            self.assertEqual({x["op_id"] for x in view},{unrelated})
            out=AMF2MemoryRAG(p).search(["备用探针","合成推导回答"],mode="normal")
            self.assertFalse(out.hits)
        final={e["op_id"]:e for e in self.a.store.export(0)}
        self.assertIsNone(final[orig]["body"]);self.assertIsNone(final[child]["body"]["answer"])
        self.assertEqual(final[child]["body"]["clipped_by"],orig)

    def test_stale_after_search_after_forward_and_one_shot(self):
        first=self.write(self.a,"纸桥红标记。")
        r=self.search("红标记");self.write(self.a,"无关新增。")
        with self.assertRaisesRegex(ValueError,"stale_memory_context"):self.prep(r)
        job=self.prep(self.search("红标记"))
        self.sync();self.b.withdraw(op(),first);self.sync()
        oid=op()
        with self.assertRaisesRegex(ValueError,"stale_input_sources"):self.rag.finish(job,oid,"はい。｜不应提交。")
        with self.assertRaisesRegex(ValueError,"stale_memory_job"):self.rag.finish(job,oid,"はい。｜不应重试。")
        self.assertFalse(any(e["op_id"]==oid for e in self.a.store.export(0)))

    def test_late_offline_answer_does_not_revive_its_withdrawn_source(self):
        orig=self.write(self.a,"离线布板试验");self.sync()
        remote=AMF2MemoryRAG(self.b);r=remote.search(["布板试验"],mode="normal")
        j=remote.prepare(r,"离线再回顾",mode="normal")
        self.a.withdraw(op(),orig)
        # The PC cannot know about the cloud deletion yet; eventual convergence is the guarantee.
        self.assertIn("离线布板试验",remote.model_input(j,mode="normal",route="pc_local").system_prompt)
        late=op();remote.finish(j,late,"ええ。｜不应复活的合成迟到答复。")
        stale=self.b.store.export(0)
        self.sync();self.a.store.ingest(stale)
        for p in (self.a,self.b):
            self.assertNotIn("不应复活",json.dumps(p.state(),ensure_ascii=False))
            self.assertNotIn(late,{t["op_id"] for t in query_memory_evidence(p)["turns"]})

    def test_generation_quote_budget_ceiling_and_duplicate_op(self):
        for i in range(7):self.write(self.a,"长引文合成资料"+str(i)+"响"*180)
        j=self.prep(self.search("长引文",limit=5,char_budget=880),byte_budget=720)
        ctx=self.rag.model_input(j,mode="normal",route="pc_local")
        injected=ctx.system_prompt[ctx.system_prompt.rindex("以下为本人普通记录"):]
        self.assertLessEqual(len(injected),880);self.assertLessEqual(len(injected.encode()),720)
        self.assertGreater(len(ctx.input_turns),0)
        self.assertEqual(len(j.source_versions),len(ctx.input_turns))
        with self.assertRaisesRegex(ValueError,"already_used"):
            self.rag.finish(j,ctx.input_turns[0],"ええ。｜不应伪造旧回执。")
        j=self.prep(self.search("长引文",limit=1))
        self.write(self.a,"普通新记录")
        with self.assertRaisesRegex(ValueError,"stale_input_sources"):
            self.rag.model_input(j,mode="normal",route="pc_local")

    def test_transitive_history_ancestor_and_no_self_reported_dependencies(self):
        a=self.write(self.a,"合成祖先：短笛。")
        b=self.write(self.a,"中间回合：调音已经完成。",depth=1)
        self.write(self.a,"无关回合。")
        job=self.prep(self.search("调音已经完成"));z=op()
        self.assertEqual(job.context.input_turns,(b,))
        self.assertNotIn("短笛",job.context.system_prompt)
        self.rag.finish(job,z,"ええ。｜关联的合成结果。")
        db={e["op_id"]:e for e in self.a.store.export(0)}
        self.assertEqual(set(db[z]["body"]["history"]),{a,b})
        self.a.withdraw(op(),a)
        self.assertFalse(self.search("中间回合").hits)
        child={e["op_id"]:e for e in self.a.store.export(0)}[z]
        self.assertIsNone(child["body"]["answer"]);self.assertEqual(child["body"]["clipped_by"],a)

    def test_inherited_agenda_real_versions_reschedule_and_delete(self):
        aid=op();self.a.state("agenda",dict(op_id=aid,title="蓝色架台",date="2030-01-01"))
        src=self.write(self.a,"那次窗边合成检修。",agenda=1)
        r=self.search("窗边合成检修");job=self.prep(r);z=op()
        self.assertEqual(job.context.input_versions,((aid,"cloud",aid),))
        self.rag.finish(job,z,"ええ。｜依赖该日程的合成回答。")
        ev={e["op_id"]:e for e in self.a.store.export(0)}
        self.assertEqual(ev[z]["body"]["sources"],[[aid,"cloud",aid]])
        self.assertEqual(ev[z]["body"]["history"],[src])
        self.sync();self.b.state("agenda",dict(op_id=op(),id=aid,title="新版架台",date="2030-01-03"));self.sync()
        self.assertFalse(self.search("窗边合成检修").hits)
        self.assertNotIn(z,{x["op_id"] for x in query_memory_evidence(self.a)["turns"]})
        self.b.state("delete",dict(id=aid,op_id=op()));self.sync()
        self.assertIsNone({e["op_id"]:e for e in self.a.store.export(0)}[z]["body"]["answer"])

    def test_partially_synchronized_or_missing_ancestor_is_not_training_evidence(self):
        original=self.write(self.a,"云端暗符号")
        self.sync()
        derived=self.write(self.b,"本地依赖祖先的紫徽章",depth=1)
        # A third isolated verifier sees only the pc stream and lacks the origin stream yet.
        third=v2.init_candidate(self.root/"third","cloud");self.addCleanup(third.stop)
        third.store.ingest(self.b.store.export(0))
        rag=AMF2MemoryRAG(third)
        self.assertFalse(rag.search(["紫徽章"],mode="normal").hits)
        self.sync()
        self.assertEqual(self.search("紫徽章").hits[0].op_id,derived)

    def test_private_cloud_expiry_wrong_pair_job_limits_and_cap(self):
        legacy=v1._Pair(self.root/"amf1.db","cloud");self.addCleanup(legacy.stop)
        with self.assertRaisesRegex(ValueError,"explicit_amf2_pair_required"):AMF2MemoryRAG(legacy)
        for i in range(7):self.write(self.a,"合成稀土试样"+str(i))
        with self.assertRaises(ValueError):self.rag.search(["稀土"],mode="private")
        for kwargs in ({"limit":6},{"char_budget":881}):
            with self.assertRaises(ValueError):self.search("稀土",**kwargs)
        r=self.search("稀土");self.assertEqual(len(r.hits),5)
        for m,route in (("private","pc_local"),("normal","cloud")):
            with self.assertRaises(ValueError):self.rag.prepare(r,"问",mode=m,route=route)
        job=self.prep(r)
        with self.assertRaisesRegex(ValueError,"stale_memory_job"):
            AMF2MemoryRAG(self.b).finish(job,op(),"はい。｜不应成功。")
        self.clock+=181
        with self.assertRaisesRegex(ValueError,"stale_memory_job"):self.rag.finish(job,op(),"はい。｜不应成功。")
        active=[self.prep(r) for _ in range(8)]
        with self.assertRaisesRegex(ValueError,"jobs_full"):self.prep(r)
        self.rag.cancel(active[0]);self.prep(r);self.rag.clear()
        with self.assertRaisesRegex(ValueError,"stale_memory_job"):self.rag.finish(active[1],op(),"はい。｜不应成功。")

    def test_full_transitive_window_silences_unrepresentable_source_not_valid_neighbor(self):
        safe=self.write(self.a,"简单独立样本带紫徽章")
        for i in range(31):self.write(self.a,"合成链节点"+str(i),depth=1)
        end=self.write(self.a,"深链样本带紫徽章",depth=1)
        original={e["op_id"]:e for e in self.a.store.export(0)}
        self.assertEqual(len(original[end]["body"]["history"]),32)
        r=self.search("紫徽章",limit=1)
        self.assertEqual([h.op_id for h in r.hits],[safe])
        j=self.prep(r)
        self.assertEqual(j.context.input_turns,(safe,))

    def test_s4_unknown_legacy_never_read_but_new_native_quote_can_commit(self):
        f=create_fixture(self.root/"migration");self.addCleanup(f.stop)
        old=op();f.cloud.state("chat",dict(op_id=old,text="未经溯源的合成朱砂"));f.settle();f.stop();migrate_fixture(f)
        new_pair=open_migrated(f,"cloud");self.addCleanup(new_pair.stop)
        self.assertEqual(new_pair.legacy_source(old)["history_provenance"],"unknown")
        rag=AMF2MemoryRAG(new_pair)
        self.assertFalse(rag.search(["合成朱砂"],mode="normal").hits)
        new=self.write(new_pair,"带完整来源的合成砚台")
        report=rag.search(["合成砚台"],mode="normal")
        job=rag.prepare(report,"请回顾",mode="normal");oid=op()
        rag.finish(job,oid,"はい。｜新的合成答复。")
        self.assertEqual({e["op_id"]:e for e in new_pair.store.export(0)}[oid]["body"]["history"],[new])
        new_pair.withdraw(op(),new)
        self.assertIsNone({e["op_id"]:e for e in new_pair.store.export(0)}[oid]["body"]["answer"])


if __name__=="__main__":unittest.main()
