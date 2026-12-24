"""Verified source packets actually enter a synthetic local model, never shared s4 answers."""
from contextlib import nullcontext
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from uuid import uuid4

from amadeus.web_amf2_runtime import AMF2LocalRuntime, LocalAccess
from amadeus.web_chat_withdrawal import init_candidate
from amadeus.web_evidence_context import EvidenceContextPreview
from amadeus.web_lifetime_cognition import LifetimeCognition
from amadeus.web_memory_window import TokenBudget
from research.clients.web_amf2_runtime213 import SyntheticLocal


def op():return str(uuid4())


class Local(SyntheticLocal):
    def __init__(self):self.contexts=[];self.hook=None
    def generate(self,ctx,prompt,cancel):
        self.contexts.append(ctx)
        if self.hook:self.hook()
        if "纸签" in ctx.system_prompt and "蓝鸟" in ctx.system_prompt:return "はい。｜蓝鸟和纸签。"
        return super().generate(ctx,prompt,cancel)


class Evidence(TestCase):
    def setUp(self):
        self.root=Path(self.enterContext(TemporaryDirectory()))
        self.p=init_candidate(self.root/"p","pc");self.addCleanup(self.p.stop)
        self.c=LifetimeCognition.initialize(self.root/"life",self.p)
        self.b=Local();self.r=AMF2LocalRuntime(self.p,self.b,cognition=self.c)
        self.preview=EvidenceContextPreview(self.r,enabled=True)
        self.a=LocalAccess("pc",nullcontext)

    def seed(self,text):
        k=op()
        self.c.capture_commit(k,"pc",lambda:self.p.finish(self.p.prepare(text,max_turns=0,max_agenda=0),
                              k,"分かった。｜知道了。"),allowed=True)
        return k

    def core(self):
        t="我长期喜欢观察蓝鸟。";k=self.seed(t)
        x=self.c.propose(k,{"category":"interest","quote":t},allowed=True)
        v=self.c.review(x["id"],expected_rev=1,decision="approve",importance="important",allowed=True)
        return k,v

    def work(self):
        original=self.seed("决定：给窗沿的册子贴纸签。")
        prep=self.p.prepare("继续。",max_turns=1,max_agenda=0);mid=op()
        self.c.capture_commit(mid,"pc",lambda:self.p.finish(prep,mid,"そう。｜好的。"),allowed=True)
        self.c.observe_window((original,),revision=prep.context.revision,committed_op=mid,stream="pc",allowed=True)
        prep=self.p.prepare("明白。",max_turns=0,max_agenda=0);new=op()
        self.c.capture_commit(new,"pc",lambda:self.p.finish(prep,new,"はい。｜好。"),allowed=True)
        self.c.observe_window((),revision=prep.context.revision,committed_op=new,stream="pc",allowed=True)
        return original

    def ask(self,prompt="这些资料能拼在一起吗？",**kw):
        return self.preview.generate(self.a,op_id=op(),prompt=prompt,**kw)

    def test_work_core_raw_rag_and_recent_shared_budget_and_native_graph(self):
        kid,_=self.core();wid=self.work();rid=self.seed("旧扳手放在第四格。")
        for i in range(33):self.seed("neutral entry "+str(i))
        newest=self.seed("今天聊珊瑚。")
        count=len(self.p.store.export(0))
        out=self.ask(queries=["旧扳手"])
        ctx=self.b.contexts[-1]
        self.assertEqual(set(out["groups"]),{"core","work"})
        self.assertEqual(out["answer"],"はい。｜蓝鸟和纸签。")
        self.assertIn("第四格",ctx.system_prompt);self.assertIn("珊瑚",ctx.history_messages[-2]["content"])
        self.assertTrue({kid,wid,rid,newest}<=set(ctx.input_turns));self.assertEqual(len(set(ctx.input_turns)),len(ctx.input_turns))
        self.r._window(ctx,"这些资料能拼在一起吗？")
        self.assertFalse(out["persisted"] or out["shared"]);self.assertEqual(count,len(self.p.store.export(0)))

    def test_review_revoke_during_model_drops_result_and_releases_only_own_ticket(self):
        _,item=self.core()
        self.b.hook=lambda:self.c.review(item["id"],expected_rev=item["rev"],decision="reject",allowed=True)
        before=self.p.store.export(0)
        with self.assertRaisesRegex(ValueError,"stale_cognition"):self.ask()
        self.assertEqual(before,self.p.store.export(0));self.assertEqual(len(self.b.contexts),1)
        self.assertFalse(self.c._jobs)
        self.b.hook=None;out=self.ask()
        self.assertNotIn("core",out["groups"])

    def test_raw_withdraw_during_model_invalidates_work_and_tickets(self):
        old=self.work()
        self.b.hook=lambda:self.p.withdraw(op(),old)
        with self.assertRaisesRegex(ValueError,"stale"):self.ask()
        self.assertFalse(self.c._jobs);self.b.hook=None;out=self.ask()
        self.assertNotIn("work",out["groups"])


    def test_fixed_loopback_actual_http_same_name_weight_change_and_missing_emit_no_chat(self):
        import json
        from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
        from threading import Thread
        from unittest.mock import patch
        from amadeus.web_amf2_runtime import LoopbackModel
        class Metadata(BaseHTTPRequestHandler):
            def log_message(self,*args):pass
            def do_GET(self):self.handle_request()
            def do_POST(self):self.handle_request()
            def handle_request(self):
                s=self.server
                raw=self.rfile.read(int(self.headers.get("Content-Length","0")))
                data=json.loads(raw) if raw else None;s.log.append((self.path,data))
                if self.path=="/api/tags":
                    s.queries+=1
                    if s.change_after and s.queries>=s.change_after:s.digest="b"*64
                if self.path in ("/api/tags","/api/ps"):
                    doc={"models":[{"name":"fixture-q4","size":1048577,"digest":s.digest,"details":{"format":"gguf"}}]
                            if s.resident or self.path=="/api/tags" else []}
                elif self.path=="/api/show":doc={"capabilities":["completion"],"model_info":{"general.architecture":"demo"}}
                elif self.path=="/api/chat":doc={"done":True,"model":"fixture-q4","message":{"role":"assistant",
                        "content":json.dumps({"ja":"そうですね。","zh":"是这样的。"})}}
                else:doc={"error":"unexpected"}
                out=json.dumps(doc).encode()
                self.send_response(200);self.send_header("Content-Length",str(len(out)));self.end_headers();self.wfile.write(out)
        with ThreadingHTTPServer(("127.0.0.1",0),Metadata) as server:
            thread=Thread(target=server.serve_forever,daemon=True);thread.start()
            try:
                with patch("amadeus.web_compute._OLLAMA_PORT",server.server_port):
                    r=AMF2LocalRuntime(self.p,LoopbackModel("fixture-q4"),cognition=self.c)
                    e=EvidenceContextPreview(r,enabled=True);self.core()
                    for resident,swap in ((False,False),(True,True),(True,False)):
                        server.log=[];server.queries=0;server.digest="a"*64;server.resident=resident;server.change_after=2 if swap else 0
                        if not resident or swap:
                            with self.assertRaises(ValueError):e.generate(self.a,op_id=op(),prompt="个人合成测试")
                            self.assertFalse(any(p=="/api/chat" for p,_ in server.log))
                            self.assertNotIn("个人合成测试",str(server.log))
                        else:
                            out=e.generate(self.a,op_id=op(),prompt="个人合成测试")
                            self.assertIn("是这样的",out["answer"])
                            p,= [v for route,v in server.log if route=="/api/chat"]
                            self.assertEqual(p["messages"][-1]["content"],"个人合成测试")
                            self.assertIn("蓝鸟",p["messages"][0]["content"]);self.assertEqual(p["options"]["num_ctx"],4096)
                    server.log=[]
                    from amadeus.web_component_evidence_reply import ComponentEvidenceReply
                    from amadeus.web_memory_component_store import ComponentStore
                    s=ComponentStore.initialize(self.root/"typed",self.root/"typed-witness",pair=op(),node="pc")
                    self.addCleanup(s.close)
                    typed=ComponentEvidenceReply(s,r.backend,enabled=True)
                    for resident,swap in ((False,False),(True,True),(True,False)):
                        server.log=[];server.queries=0;server.digest="a"*64;server.resident=resident;server.change_after=2 if swap else 0
                        if not resident or swap:
                            with self.assertRaises(ValueError):typed.generate(self.a,op_id=op(),prompt="类型化合成正文")
                            self.assertFalse(any(p=="/api/chat" for p,_ in server.log))
                            self.assertNotIn("类型化合成正文",str(server.log))
                        else:
                            out=typed.generate(self.a,op_id=op(),prompt="类型化合成正文")
                            self.assertIn("是这样的",typed.answer(self.a,out["answer"]))
                            body,=[x for p,x in server.log if p=="/api/chat"]
                            self.assertEqual(body["options"]["num_ctx"],4096)
                            self.assertEqual(body["messages"][-1]["content"],"类型化合成正文")
                    server.log=[]
                    receipt=r.chat(self.a,op_id=op(),prompt="普通路径")
                    self.assertIn("是这样的",r.answer(self.a,receipt["op_id"]))
                    self.assertEqual(len([p for p,_ in server.log if p=="/api/chat"]),1)
            finally:
                server.shutdown();thread.join(3)

    def test_disabled_private_wrong_route_qq_and_unversioned_persistence_refuse(self):
        for mode,route,ch in (("private","pc_local","pc"),("normal","cloud","web"),("normal","pc_local","qq")):
            with self.assertRaises(ValueError):
                self.preview.generate(LocalAccess(ch,nullcontext,mode,route),op_id=op(),prompt="你好")
        with self.assertRaisesRegex(ValueError,"typed_approval"):self.ask(persist=True)
        self.preview.configure(False)
        with self.assertRaisesRegex(ValueError,"disabled"):self.ask()
        self.assertFalse(self.b.contexts);self.assertFalse(self.c._jobs)
        self.assertFalse(self.p.store.export(0))

    def test_all_or_nothing_budget_and_concurrent_change_in_route(self):
        self.core();self.work();prompt="好。"
        b=self.r.token_budget
        base=self.p.prepare(prompt,max_turns=0,max_agenda=0).context
        cost=b.message_cost("user",prompt)+b.message_cost("system",base.system_prompt)+b.output_reserve+24
        self.r.token_budget=TokenBudget(context_limit=cost+100,output_reserve=b.output_reserve)
        out=self.ask(prompt);self.assertFalse(out["groups"]);self.assertFalse(out["evidenceLines"])
        self.b.hook=lambda:self.preview.configure(False)
        with self.assertRaisesRegex(ValueError,"cancel"):self.ask(prompt)
        self.assertFalse(self.c._jobs)
