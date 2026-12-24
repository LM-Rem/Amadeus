"""#213 synthetic daily AMF2 channel, HTTPS + mTLS sync, scoped cancellation, no providers."""
from contextlib import closing, contextmanager, nullcontext
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, Thread
import sqlite3
import json
import unittest
from unittest.mock import patch
from uuid import uuid4

from amadeus import web_chat_withdrawal as native
from tests.test_web_amf2_planner210 import Executor
from amadeus.web_amf2_planner import AMF2LocalPlanner
from amadeus.web_lifetime_cognition import LifetimeCognition
from amadeus.web_amf2_runtime import AMF2LocalRuntime, LocalAccess, LoopbackModel
from amadeus.web_memory_incremental_index import AMF2IncrementalIndex
from amadeus.web_memory_window import TokenBudget
from amadeus.web_transport import TransportError
from research.clients.web_amf2_migration145 import create_fixture,migrate_fixture,open_migrated
from research.clients.web_amf2_runtime213 import Browser,SyntheticLocal,make_preview,serving,smoke
from research.clients.web_tls_fixture import make_test_pair
from tests.test_web_lan import _OPENSSL
from tests.test_web_private_pair import backup

def op():return str(uuid4())

class Probe(SyntheticLocal):
    def __init__(self):
        self.log=[];self.online=True;self.hook=None
    def ready(self):return self.online
    def generate(self,ctx,prompt,cancel):
        self.log.append(ctx)
        if self.hook:self.hook()
        return super().generate(ctx,prompt,cancel)

class Runtime(unittest.TestCase):
    def setUp(self):
        self.root=Path(self.enterContext(TemporaryDirectory()))
        self.p=native.init_candidate(self.root/"a","cloud");self.addCleanup(self.p.stop)
        self.backend=Probe();self.r=AMF2LocalRuntime(self.p,self.backend)
        self.web=LocalAccess("web",nullcontext);self.qq=LocalAccess("qq",nullcontext)
    def write(self,text):
        k=op();self.p.finish(self.p.prepare(text,max_turns=0,max_agenda=0),k,"はい。｜好的。");return k
    def chat(self,text,qs=(),**kw):
        return self.r.chat(self.web,op_id=op(),prompt=text,queries=qs,**kw)
    def body(self,key):
        # Inspect only this synthetic fixture; export(0) intentionally returns a bounded page.
        with closing(sqlite3.connect(self.p.store.path)) as db:
            return json.loads(db.execute("SELECT body FROM events WHERE op_id=?",(key,)).fetchone()[0])

    def test_recent_plus_actual_old_quote_and_timed_agenda_all_frozen_no_duplicates(self):
        oldest=self.write("云纹扳手放在第四格。")
        for i in range(34):self.write("中间独立合成内容"+str(i))
        latest=self.write("合成短时连续话题。")
        agenda=op();self.p.state("agenda",dict(op_id=agenda,title="合成校验日程",date="2027-02-11"))
        result=self.r.chat(self.qq,op_id=op(),prompt="原来的位置和日程呢？",queries=["云纹扳手"])
        ctx=self.backend.log[-1];body=self.body(result["op_id"])
        self.assertIn("第四格",ctx.system_prompt);self.assertIn("2027-02-11",ctx.system_prompt)
        self.assertIn(latest,ctx.input_turns);self.assertIn(oldest,ctx.input_turns)
        self.assertEqual(ctx.input_turns.count(oldest),1)
        self.assertEqual(set(body["history"]),set(ctx.input_turns))
        self.assertEqual(body["sources"],[[agenda,"cloud",agenda]])
        self.assertGreater(result["recent"],0)
        self.assertIn("第四格",self.r.answer(self.web,result["op_id"]))
        self.p.state("agenda",dict(op_id=op(),id=agenda,title="新时间合成",date="2027-02-13"))
        with self.assertRaisesRegex(ValueError,"unavailable"):self.r.answer(self.web,result["op_id"])

    def test_plain_recent_only_not_arbitrary_old_memory_or_irrelevant_agenda(self):
        forbidden=self.write("不应关联的很老标记。")
        for i in range(34):self.write("普通近期问答 "+str(i))
        self.p.state("agenda",dict(op_id=op(),title="无关日期",date="2027-04-05"))
        result=self.chat("你好");ctx=self.backend.log[-1]
        self.assertNotIn(forbidden,ctx.input_turns);self.assertTrue(ctx.history_messages)
        self.assertNotIn("无关日期",ctx.system_prompt)
        self.assertEqual(self.body(result["op_id"])["sources"],[])

    def test_incremental_result_used_only_after_explicit_query_in_same_pair(self):
        idx=AMF2IncrementalIndex(self.p);self.addCleanup(idx.clear)
        idx.build_step(mode="normal");self.r=AMF2LocalRuntime(self.p,self.backend,index=idx)
        source=self.write("云纹扳手在第四格。")
        with patch.object(idx,"search_report",wraps=idx.search_report) as q:
            self.chat("你好");q.assert_not_called()
            item=self.chat("查一查",["云纹扳手"]);q.assert_called_once()
        self.assertIn(source,self.body(item["op_id"])["history"]);self.assertIn("第四格",self.backend.log[-1].system_prompt)
        self.r.withdraw(self.qq,op(),source)
        with self.assertRaises(ValueError):self.chat("查一查",["云纹扳手"])
        idx.build_step(mode="normal");result=self.chat("查一查",["云纹扳手"])
        self.assertEqual(result["inputs"],0);self.assertNotIn("第四格",self.backend.log[-1].system_prompt)

    def test_concurrent_revocation_cancel_and_route_reject(self):
        self.write("云纹扳手在第四格。")
        for a in (replace(self.web,route="cloud"),replace(self.web,mode="private"),replace(self.web,channel="outside")):
            with self.assertRaises(ValueError):self.r.chat(a,op_id=op(),prompt="你好")
        self.assertFalse(self.backend.log)
        self.backend.online=False
        with self.assertRaisesRegex(ValueError,"unavailable"):self.chat("你好")
        self.backend.online=True
        arrived=Event();release=Event();errors=[]
        def hook():arrived.set();release.wait(4)
        self.backend.hook=hook;key=op()
        def run():
            try:self.r.chat(self.web,op_id=key,prompt="查试验",queries=["云纹扳手"])
            except ValueError as e:errors.append(str(e))
        t=Thread(target=run);t.start()
        try:
            self.assertTrue(arrived.wait(3))
            with self.assertRaisesRegex(ValueError,"busy"):self.chat("并发测试")
            self.r.clear()
        finally:release.set();t.join(5)
        self.assertFalse(t.is_alive());self.assertEqual(len(errors),1)
        self.assertNotIn(key,[v["op_id"] for v in self.p.store.export(0)])

    def test_stale_during_generation_never_committed_or_retried(self):
        key=self.write("云纹扳手在第四格。")
        self.backend.hook=lambda:self.p.withdraw(op(),key)
        with self.assertRaisesRegex(ValueError,"stale"):self.chat("合成回顾",["云纹扳手"])
        self.assertEqual(len(self.backend.log),1)
        self.assertEqual(len(self.p.store.export(0)),2)
        self.backend.hook=None
        with self.assertRaisesRegex(ValueError,"already_used"):
            self.r.chat(self.web,op_id=key,prompt="重放测试")
        self.assertEqual(len(self.backend.log),1)

    def test_window_refusal_does_not_dispatch_or_commit(self):
        self.r=AMF2LocalRuntime(self.p,self.backend,token_budget=TokenBudget(context_limit=64,output_reserve=32))
        with self.assertRaisesRegex(ValueError,"budget"):self.chat("你好")
        self.assertFalse(self.backend.log);self.assertFalse(self.p.store.export(0))

    def test_legacy_s4_excluded_from_recent_and_recall_fresh_only(self):
        f=create_fixture(self.root/"migration");self.addCleanup(f.stop)
        k=op();f.cloud.state("chat",dict(op_id=k,text="旧来源不明：朱砂。"))
        f.settle();f.stop();migrate_fixture(f);pair=open_migrated(f,"pc");self.addCleanup(pair.stop)
        r=AMF2LocalRuntime(pair,self.backend)
        out=r.chat(LocalAccess("pc",nullcontext),op_id=op(),prompt="查询",queries=["朱砂"])
        ctx=self.backend.log[-1];self.assertFalse(ctx.input_turns)
        self.assertNotIn("朱砂",ctx.system_prompt);self.assertEqual(out["inputs"],0)
        self.assertEqual(pair.legacy_source(k)["history_provenance"],"unknown")

    @unittest.skipUnless(_OPENSSL,"temporary TLS fixture requires OpenSSL")
    def test_real_https_and_mtls_pc_withdraw_then_backup_replay_old_fails(self):
        tls=self.root/"tls";tls.mkdir();sc,cl=make_test_pair(tls,_OPENSSL)
        fresh=native.init_candidate(self.root/"pc","pc");path=fresh.store.path;fresh.stop()
        password="only-for-this-isolated-synthetic-test"
        with serving(self.p.listener(port=0,tls=sc)) as peer:
            pc=native.ChatPairV2(path,"pc",peer_port=peer.server_port,tls=cl);self.addCleanup(pc.stop)
            with serving(make_preview(self.p,password,sc["cert"],sc["key"],channel="web")) as web, \
                 serving(make_preview(pc,password,sc["cert"],sc["key"],channel="pc")) as desk:
                cloud,local=Browser(web,sc["ca"]),Browser(desk,sc["ca"])
                self.assertEqual(cloud.post("chat",{"op_id":op(),"text":"未登录"})[0],401)
                for client in (cloud,local):self.assertEqual(client.post("login",{"password":password,"device_name":"合成"})[0],200)
                x,y=op(),op()
                self.assertEqual(cloud.post("chat",{"op_id":x,"text":"云纹扳手在第四格。"})[0],200)
                for _ in range(3):pc.sync_once()
                s,b=local.post("chat",{"op_id":y,"text":"位置呢？","queries":["云纹扳手"]})
                self.assertEqual(s,200,b);self.assertIn("第四格",b["answer"])
                for _ in range(3):pc.sync_once()
                snap=self.root/"old.db";backup(pc.store.path,snap)
                self.assertEqual(local.post("withdraw",{"op_id":op(),"target":x})[0],200)
                for _ in range(3):pc.sync_once()
                for node,r in ((pc,desk.runtime),(self.p,web.runtime)):
                    node.rebuild_checked()
                    for k in (x,y):
                        with self.assertRaisesRegex(ValueError,"unavailable"):r.answer(self.web,k)
                self.assertEqual(cloud.post("chat",{"op_id":op(),"text":"你好","channel":"qq"})[0],400)
                self.assertEqual(cloud.post("logout",{})[0],200)
                self.assertEqual(cloud.post("chat",{"op_id":op(),"text":"已退出"})[0],401)
                backup(snap,pc.store.path)
                with self.assertRaises(TransportError):pc.state()
                with self.assertRaises(ValueError):desk.runtime.answer(self.web,y)

    def test_local_ollama_adapter_no_remote_or_missing_gguf_no_generation(self):
        with self.assertRaises(ValueError):LoopbackModel("model-cloud")
        b=LoopbackModel("gemma-local")
        with patch.object(b._backend,"models",return_value=["gemma-local"]), \
             patch.object(b._backend,"_call",return_value={"details":{"format":"gguf"},"remote_host":"remote"}), \
             patch.object(b._backend,"reply") as reply:
            self.assertFalse(b.ready())
            with self.assertRaisesRegex(ValueError,"unavailable"):b.generate(None,"test",Event())
            reply.assert_not_called()


    def instruments(self,*,enabled=True):
        self.backend.model="gemma-local"
        executor=Executor()
        planner=AMF2LocalPlanner(executor,self.backend.model,enabled=enabled)
        cog=LifetimeCognition.initialize(self.root/"cog.db",self.p)
        self.r=AMF2LocalRuntime(self.p,self.backend,planner=planner,cognition=cog)
        return executor,planner,cog

    def test_planner_one_current_text_local_only_and_exact_sourced_pending(self):
        executor,planner,cog=self.instruments(enabled=False)
        self.write("云纹扳手在第四格。")
        v=self.chat("我长期喜欢园艺。")
        self.assertFalse(executor.calls);self.assertEqual(v["proposal"],"none")
        planner.configure(True)
        executor.raw={"queries":["云纹扳手"],"remember":{"category":"preference","quote":"我一直喜欢阅读。"}}
        key=op()
        v=self.r.chat(self.qq,op_id=key,prompt="我一直喜欢阅读。")
        self.assertEqual(executor.calls,[("gemma-local","我一直喜欢阅读。")])
        self.assertIn("第四格",self.backend.log[-1].system_prompt)
        self.assertEqual(v["proposal"],"pending");self.assertEqual(v["inputs"],1)
        p,=cog.list(allowed=True)
        self.assertEqual((p["role"],p["origin_channel"],p["quote"],p["source"]["op_id"]),
                         ("user","qq","我一直喜欢阅读。",key))
        self.assertEqual([],cog.list("approved",allowed=True))
        with self.assertRaisesRegex(ValueError,"already_used"):
            self.r.chat(self.qq,op_id=key,prompt="我一直喜欢阅读。")
        self.assertEqual(len(executor.calls),1)
        self.r.withdraw(self.web,op(),key);self.assertFalse(cog.list(allowed=True))


    def test_actual_eviction_creates_source_linked_work_preview_not_model_injection(self):
        _,_,cog=self.instruments(enabled=False)
        source=self.chat("决定：本轮给蓝盒贴上纸签。")["op_id"]
        mid=self.chat("继续。")
        self.assertEqual(mid["window"],"observed")
        self.assertEqual(self.backend.log[-1].input_turns,(source,))
        b=self.r.token_budget;prompt="收到。"
        baseline=self.p.prepare(prompt,mode="normal",max_turns=0,max_agenda=0).context
        sys=baseline.system_prompt.replace("当前有效日程：暂无。","本轮未列出的日程不代表不存在。")
        tight=24+b.output_reserve+b.message_cost("user",prompt)+b.message_cost("system",sys)+2
        self.r.token_budget=TokenBudget(context_limit=tight,output_reserve=b.output_reserve)
        out=self.chat(prompt)
        self.assertEqual((out["recentBoundary"],out["recent"],out["window"]),("token_budget",0,"observed"))
        preview=cog.work_summary(stream="web",budget=b,available_tokens=320,allowed=True)
        self.assertIn("纸签",preview["content"]);self.assertIn(source,preview["input_turns"])
        self.assertNotIn("纸签",self.backend.log[-1].system_prompt)
        self.assertEqual([],self.body(out["op_id"])["history"])
        self.r.withdraw(self.web,op(),source)
        self.assertFalse(cog.work_summary(stream="web",budget=b,allowed=True)["content"])

    def test_revoke_planner_during_generation_denies_commit_and_no_implicit_retry(self):
        executor,planner,cog=self.instruments()
        executor.raw={"queries":["云纹扳手"],"remember":None};source=self.write("云纹扳手在第四格。")
        self.backend.hook=lambda:(planner.configure(False),planner.configure(True))
        with self.assertRaisesRegex(ValueError,"stale_memory_plan"):self.chat("扳手在哪？")
        self.assertEqual(len(executor.calls),1);self.assertEqual(len(self.backend.log),1)
        self.assertEqual([source],[v["op_id"] for v in self.p.store.export(0)])
        self.assertFalse(cog.list(allowed=True))


    def test_policy_change_after_native_finish_only_suppresses_note(self):
        executor,planner,cog=self.instruments()
        key=op();original=cog.capture_commit
        def later(k,ch,commit,**kw):
            value=original(k,ch,commit,**kw)
            planner.configure(False)
            return value
        with patch.object(cog,"capture_commit",side_effect=later),patch.object(self.p,"finish",wraps=self.p.finish) as finish:
            out=self.r.chat(self.web,op_id=key,prompt="我喜欢纸桥")
        self.assertEqual(finish.call_count,1);self.assertTrue(self.r.answer(self.web,key))
        self.assertEqual(out["proposal"],"not_stored");self.assertFalse(cog.list(allowed=True))
        self.assertEqual(len(executor.calls),1)

    def test_revoke_access_inside_planner_no_chat_dispatch(self):
        executor,_,cog=self.instruments();allowed=[True]
        @contextmanager
        def guard():
            if not allowed[0]:raise ValueError("grant_revoked")
            yield
        executor.dispatch=lambda:allowed.__setitem__(0,False)
        with self.assertRaisesRegex(ValueError,"grant_revoked"):
            self.r.chat(LocalAccess("pc",guard),op_id=op(),prompt="我喜欢纸桥")
        self.assertEqual(len(executor.calls),1)
        self.assertFalse(self.backend.log);self.assertFalse(self.p.store.export(0));self.assertFalse(cog.list(allowed=True))

    def test_side_effect_failure_before_and_after_true_commit_never_reexecutes(self):
        executor,_,cog=self.instruments()
        prompt="我喜欢纸桥";key=op()
        def fail_after(k,ch,commit,**kw):
            commit()
            raise OSError("synthetic post-commit failure")
        for failure in (OSError("synthetic sidecar preflight failure"),fail_after):
            key=op()
            with patch.object(cog,"capture_commit",side_effect=failure),patch.object(self.p,"finish",wraps=self.p.finish) as finish:
                v=self.r.chat(self.web,op_id=key,prompt=prompt)
            self.assertEqual(v["proposal"],"annotation_unavailable");self.assertEqual(finish.call_count,1)
            self.assertTrue(self.r.answer(self.web,key))
        with patch.object(cog,"propose",side_effect=ValueError("synthetic unavailable")):
            key=op();v=self.r.chat(self.web,op_id=key,prompt=prompt)
        self.assertEqual(v["proposal"],"not_stored");self.assertTrue(self.r.answer(self.web,key))
        with patch.object(self.p,"finish",side_effect=OSError("synthetic ambiguous native write")) as finish:
            with self.assertRaises(OSError):self.chat(prompt)
            self.assertEqual(finish.call_count,1)
        self.assertFalse(cog.list(allowed=True));self.assertEqual(len(executor.calls),4)

    def test_105_sequential_commits_keep_recent_except_explicit_bounded_lineage_resets(self):
        ops=[];reset=[]
        for i in range(105):
            key=op();v=self.r.chat(self.web,op_id=key,prompt="Synthetic-turn-"+str(i))
            ctx=self.backend.log[-1];h=self.body(key)["history"]
            self.assertLessEqual(len(h),32);self.assertTrue(set(ctx.input_turns)<=set(h))
            self.assertTrue(self.r.answer(self.web,key))
            if ops and ops[-1] not in ctx.input_turns:
                self.assertEqual(v["recentBoundary"],"source_limit")
                self.assertEqual(ctx.history_messages,());self.assertFalse(h);reset.append(i)
            elif ops:
                self.assertEqual(ctx.history_messages[-2]["content"],"Synthetic-turn-"+str(i-1))
            ops.append(key)
        self.assertEqual(reset,[33,66,99]);self.r.withdraw(self.web,op(),ops[5])
        with self.assertRaises(ValueError):self.r.answer(self.web,ops[32])
        self.assertTrue(self.r.answer(self.web,ops[-1]))

    @unittest.skipUnless(_OPENSSL,"temporary TLS fixture requires OpenSSL")
    def test_https_trusted_channel_three_hosts_no_real_qq_or_models(self):
        executor,planner,cog=self.instruments()
        tls=self.root/"tls-three";tls.mkdir();sc,_=make_test_pair(tls,_OPENSSL)
        for channel in ("web","pc","qq"):
            prompt="我一直喜欢阅读。"
            executor.raw={"queries":[],"remember":{"category":"interest","quote":prompt}}
            pw="temporary-synthetic-only-password";key=op()
            with serving(make_preview(self.p,pw,sc["cert"],sc["key"],channel=channel,
                                      backend=self.backend,planner=planner,cognition=cog)) as host:
                browser=Browser(host,sc["ca"])
                self.assertEqual(browser.post("login",{"password":pw,"device_name":"synthetic"})[0],200)
                self.assertEqual(browser.post("chat",{"op_id":key,"text":prompt,"channel":"qq"})[0],400)
                status,out=browser.post("chat",{"op_id":key,"text":prompt})
                self.assertEqual((status,out.get("channel"),out.get("proposal")),(200,channel,"pending"),out)
                self.assertEqual(browser.post("logout",{})[0],200)
                self.assertEqual(browser.post("chat",{"op_id":op(),"text":prompt})[0],401)
            record=next(v for v in cog.list(allowed=True) if v["source"]["op_id"]==key)
            self.assertEqual(record["origin_channel"],channel)
        self.assertEqual(len(executor.calls),3)

if __name__=="__main__":unittest.main()

