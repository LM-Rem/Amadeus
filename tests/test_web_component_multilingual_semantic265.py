"""Synthetic multilingual fake Ollama + actual native persistence/HTTPS daily handler."""
from contextlib import nullcontext,contextmanager,closing
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from http.client import HTTPSConnection
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from unittest import TestCase
from uuid import uuid4
import json,math

from amadeus.web_component_multilingual_semantic import (PersistentSemanticMemory,SemanticConfig,QUERY_PREFIX,
    ASSISTANT_PREFIX,specific_semantic_recall)
from amadeus.web_memory_component_store import ComponentStore
from amadeus.web_memory_component_index import ComponentMemoryIndex
from amadeus.web_amf2_runtime import LocalAccess
from amadeus.web_component_evidence_reply import ComponentEvidenceReply
from amadeus.web_component_persistent_host import persistent_host
from tests import test_web_component_persistent_qq249 as hostfx

MODEL="synthetic-embedding265:local";DIGEST="a"*64;DIM=16
GOLD="青铜观测札记的登记代号是鹭羽三十七。"
OTHER="铜制植物标本存档编号是长藤十一。"
DISTRACTOR="北边餐馆的预订写在周四。"
PARA="你还记得以前那本金属观察笔记用什么识别名吗？"
JA="以前の金属の観測メモの登録名は何だったっけ？"
MISS="你还记得五年前西边餐馆的预订编号吗？"
LONG="你还记得那本在露天环境里长期记录特殊现象、用金属封面装订且和过去讨论遥远实验相关的手写观察笔记最终登记用的名字具体叫什么吗？"
NO_TERMS="你还记得上次那本叫“金属观察笔记”的东西登记名吗？"
def uid():return str(uuid4())
def v(*x):return list(x)+[0.]*(DIM-len(x))


class Wire:
    def __init__(self):
        self.posts=[];self.meta=[];self.digest=DIGEST;self.resident=True;self.vram=0;self.change=False
        parent=self
        class Handler(BaseHTTPRequestHandler):
            def log_message(self,*_):pass
            def reply(self,obj):
                data=json.dumps(obj,ensure_ascii=False).encode()
                self.send_response(200);self.send_header("Content-Length",str(len(data)));self.end_headers();self.wfile.write(data)
            def do_GET(self):
                parent.meta.append(self.path)
                row={"name":MODEL,"model":MODEL,"size":2**24,"digest":parent.digest,"details":{"format":"gguf"},
                    "size_vram":parent.vram}
                if self.path=="/api/tags":self.reply({"models":[row]})
                elif self.path=="/api/ps":self.reply({"models":[row] if parent.resident else []})
                else:raise AssertionError(self.path)
            def do_POST(self):
                body=json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                if self.path=="/api/show":
                    self.reply({"capabilities":["embedding"],"details":{"format":"gguf"},"model_info":{"test.embedding_length":DIM}})
                elif self.path=="/api/embed":
                    parent.posts.append(body)
                    def vector(t):
                        if t.startswith((QUERY_PREFIX,ASSISTANT_PREFIX)):
                            q=t.split("\nQuery: ",1)[1]
                            if "餐馆" in q:return v(.54,.53,.4,.51)
                            if any(x in q for x in ("金属","観測","青铜","观测","笔记","登记","代号")):return v(.62,.59,0,.52)
                            if "约定" in q:return v(0,0,0,0,1)
                            return v(0,0,0,0,0,1)
                        if t==GOLD:return v(1)
                        if t==OTHER:return v(0,1)
                        if t==DISTRACTOR:return v(0,0,1)
                        if "约定" in t:return v(0,0,0,0,1)
                        return v(0,0,0,0,0,0,1)
                    vectors=[vector(x) for x in body["input"]]
                    if parent.change:parent.digest="b"*64
                    self.reply({"model":MODEL,"embeddings":vectors})
                else:raise AssertionError(self.path)
        self.http=ThreadingHTTPServer(("127.0.0.1",0),Handler)
        self.thread=Thread(target=self.http.serve_forever,kwargs={"poll_interval":.02},daemon=True);self.thread.start()
    def stop(self):self.http.shutdown();self.http.server_close();self.thread.join(3)
    def config(self,**kw):
        return SemanticConfig(MODEL,DIGEST,DIM,enabled=True,port=self.http.server_port,**kw)


class ProjectionTests(TestCase):
    def setUp(self):
        self.root=Path(self.enterContext(TemporaryDirectory(prefix="amadeus-semantic265-"))).resolve()
        self.store=ComponentStore.initialize(self.root/"a",self.root/"floor",pair=uid(),node="cloud")
        self.addCleanup(self.store.close)
        self.peer=ComponentStore.initialize(self.root/"peer",self.root/"peer-floor",pair=self.store.pair,node="pc")
        self.addCleanup(self.peer.close)
        self.idx=ComponentMemoryIndex.initialize(self.root/"lexical",self.store);self.addCleanup(self.idx.close)
        self.wire=Wire();self.addCleanup(self.wire.stop);self.allowed=True
        @contextmanager
        def gate():
            if not self.allowed:raise ValueError("access_revoked")
            yield
        self.access=LocalAccess("web",gate)
        self.gold,_=self.turn(GOLD);self.other,_=self.turn(OTHER);self.turn(DISTRACTOR)
        self.path=self.root/"semantic"
        self.sem=self.open();self.addCleanup(lambda:self.sem.close())
    def open(self,**kw):
        return PersistentSemanticMemory(self.path,self.store,self.idx,self.wire.config(**kw),allow_create=True)
    def turn(self,txt,answer="はい。｜合成答复。"):
        return self.store.append_turn(uid(),txt,answer,context=self.store.freeze((),mode="normal"),mode="normal")
    def build(self,max_steps=200):
        for _ in range(max_steps):
            r=self.sem.build_step(self.access)
            if r["cursor"]>=r["last"] or r["vectors"]>=r["maxVectors"]:return r
        self.fail("fixture indexing did not complete")
    def find(self,query=PARA,**kw):
        return self.sem.retrieve(["金属观察笔记"],self.access,semantic_query=query,**kw)
    def sync(self):
        for a,b in ((self.store,self.peer),(self.peer,self.store)):
            after=b.stats(mode="normal")["received"]
            while batch:=a.export(after,mode="normal"):
                b.ingest(batch,authenticated_peer=a.node,mode="normal");after+=len(batch)

    def test_real_fake_wire_prefix_cpu_candidate_margin_and_lexical_default(self):
        st=self.build()
        self.assertEqual(st["vectors"],3);self.assertEqual(st["vectorBytes"],3*DIM)
        self.assertTrue(st["complete"])
        self.assertNotIn(GOLD.encode(),self.path.read_bytes())
        self.assertTrue(all(p["options"]=={"num_gpu":0,"num_ctx":1024} and p["truncate"] is False for p in self.wire.posts))
        self.assertTrue(all(not x.startswith(QUERY_PREFIX) for p in self.wire.posts for x in p["input"]))
        for q in (PARA,JA):
            r=self.find(q)
            self.assertNotIn(self.gold,r.refs)
            self.assertIn(self.gold,{x.ref for x in r.semantic_candidates})
            r=self.find(q,include_semantic_only=True)
            self.assertIn(self.gold,r.semantic_only);self.assertIn("candidate_ambiguous",r.fallback)
            self.assertIn(QUERY_PREFIX+q,self.wire.posts[-1]["input"])
        before=len(self.wire.posts)
        self.assertFalse(self.sem.retrieve(["你好"],self.access,semantic_query="你好",include_semantic_only=True).refs)
        self.assertEqual(before,len(self.wire.posts))
        # Low-margin candidate does not imply a fact. Negative intentionally
        # has misleading neighbors, which must remain marked as candidate only.
        miss=self.sem.retrieve(["西边餐馆"],self.access,semantic_query=MISS,include_semantic_only=True)
        self.assertTrue(miss.semantic_candidates);self.assertEqual(miss.fallback,"candidate_ambiguous")

    def test_incremental_native_cursor_reopen_and_withdraw(self):
        for i in range(128):self.turn("合成长期记录 "+str(i))
        st=self.build();self.assertEqual(st["vectors"],131)
        cursor=st["cursor"];before=len(self.wire.posts)
        self.sem.close();self.sem=self.open()
        self.assertEqual(self.sem.stats()["cursor"],cursor);self.assertEqual(self.sem.stats()["vectors"],131)
        self.build();self.assertEqual(len(self.wire.posts),before)
        newest,_=self.turn("新的合成长期记录")
        st=self.build()
        self.assertEqual(st["vectors"],132);self.assertGreater(st["cursor"],cursor)
        self.assertEqual(len(self.wire.posts),before+1)
        old=self.find(include_semantic_only=True)
        self.sync()
        self.peer.withdraw(uid(),"turn",self.gold.operation,mode="normal");self.sync()
        self.assertNotIn(self.gold,self.find(include_semantic_only=True).refs)
        self.assertEqual(self.sem.stats()["vectors"],131)
        with self.assertRaises(ValueError):self.store.freeze(old.refs,mode="normal",revision=old.revision)
        self.sem.close();self.sem=self.open()
        self.build();self.assertNotIn(self.gold,self.find(include_semantic_only=True).refs)

    def test_cpu_identity_and_shape_failure_no_inference_or_result(self):
        self.wire.vram=1024
        self.assertEqual(self.sem.build_step(self.access)["fallback"],"local_unavailable")
        self.assertFalse(self.wire.posts)
        self.wire.vram=0;self.wire.resident=False
        self.assertEqual(self.sem.build_step(self.access)["fallback"],"local_unavailable")
        self.assertFalse(self.wire.posts)
        self.wire.resident=True;self.build()
        self.wire.change=True
        r=self.find(include_semantic_only=True)
        self.assertFalse(r.semantic_candidates);self.assertEqual(r.fallback,"local_unavailable")
        self.assertEqual(self.sem.stats()["vectors"],0)
        self.wire.change=False;self.wire.digest=DIGEST;self.build()
        self.assertIn(self.gold,self.find(include_semantic_only=True).refs)

    def test_revoked_private_disable_and_projection_identity(self):
        self.build();self.allowed=False
        with self.assertRaisesRegex(ValueError,"access_revoked"):self.find()
        self.assertEqual(self.sem.stats()["vectors"],0)
        self.allowed=True;self.build()
        with self.assertRaisesRegex(ValueError,"ordinary_local_semantic_only"):
            self.sem.retrieve(["观测笔记"],LocalAccess("web",nullcontext,mode="private"))
        self.assertEqual(self.sem.stats()["vectors"],0)
        self.build();self.sem.configure(False,self.access)
        self.assertEqual(self.sem.stats()["vectors"],0)
        self.sem.close()
        with self.assertRaisesRegex(ValueError,"semantic_projection_identity"):
            PersistentSemanticMemory(self.path,self.store,self.idx,SemanticConfig(MODEL,"b"*64,DIM,enabled=True,
                port=self.wire.http.server_port),allow_create=False)
        self.sem=self.open()

    def test_bounded_capacity_and_long_source_no_truncation(self):
        self.sem.clear();self.sem.close()
        self.path=self.root/"small";self.sem=self.open(max_vectors=2)
        self.turn("甲"*1800)
        st=self.build()
        self.assertEqual(st["vectors"],2);self.assertFalse(st["complete"])
        r=self.find(include_semantic_only=True)
        self.assertTrue(r.partial)
        self.assertTrue(all(len(t.encode())<=2048 for p in self.wire.posts for t in p["input"]))

    def test_no_lexical_terms_concrete_semantic_and_role_filter(self):
        self.assertTrue(specific_semantic_recall(LONG))
        from amadeus.web_component_recall_strategy import natural_memory_hint
        self.assertEqual(natural_memory_hint(NO_TERMS).queries,())
        self.assertTrue(specific_semantic_recall(NO_TERMS))
        self.assertFalse(specific_semantic_recall("你还记得那件事吗？"))
        self.build()
        r=self.sem.retrieve([],self.access,semantic_query=LONG,include_semantic_only=True)
        self.assertIn(self.gold,r.semantic_only)
        count=len(self.wire.posts)
        r=self.sem.retrieve([],self.access,semantic_query="你还记得那件事吗？",include_semantic_only=True)
        self.assertFalse(r.refs);self.assertEqual(len(self.wire.posts),count)
        self.sem.clear();self.sem.close();self.path=self.root/"all-roles";self.sem=self.open(roles=("user","assistant","agenda"))
        _,a=self.turn("用户话题","私は約束した。｜角色约定先检查笔记。")
        self.build()
        r=self.sem.retrieve(["约定"],self.access,roles=("assistant",),include_semantic_only=True)
        self.assertIn(a,r.refs)
        self.assertTrue(all(x.startswith(ASSISTANT_PREFIX) for x in self.wire.posts[-1]["input"]))


class DailySynthetic(TestCase):
    setUpClass=classmethod(hostfx.PersistentQQTests.setUpClass.__func__)
    setUp=hostfx.PersistentQQTests.setUp
    web=hostfx.PersistentQQTests.web

    def test_actual_https_natural_queries_share_gate_and_restart_then_private_purge(self):
        wire=Wire();self.addCleanup(wire.stop)
        config=wire.config(fixture=True)
        with persistent_host(self.spec,hostfx.PW,allow_start=True,synthetic_fixture=True,semantic_config=config) as s:
            b=self.web(s);token=next(iter(s.sessions));lane=s.daily.lane(token)
            gold,_=s.daily.store.append_turn(uid(),GOLD,"はい。｜明白。",context=s.daily.store.freeze((),mode="normal"),mode="normal")
            s.daily.store.append_turn(uid(),OTHER,"はい。｜明白。",context=s.daily.store.freeze((),mode="normal"),mode="normal")
            access=s.daily.access(s,token,lane)
            self.assertIs(s.daily.run.inference_host,s.daily.idle_summary)
            for _ in range(10):
                st=s.daily.build_semantic(access)
                if st["complete"]:break
            self.assertEqual(st["vectors"],2)
            def status(browser,server):
                with closing(HTTPSConnection("127.0.0.1",server.server_port,context=browser.ssl,timeout=5)) as conn:
                    conn.request("GET","/api/live/status",headers=browser.headers)
                    r=conn.getresponse();self.assertEqual(r.status,200);return json.loads(r.read())
            cov=status(b,s)["semantic_coverage"]
            self.assertEqual(cov["indexed"],2);self.assertFalse(cov["lifetime_semantic_full"])
            self.assertTrue(cov["complete_for_configured_roles"]);self.assertIn("未命中不代表不存在",cov["note"])
            captured=[];original=s.daily.run.backend.generate
            def generation(ctx,prompt,cancel):
                captured.append(ctx);return original(ctx,prompt,cancel)
            s.daily.run.backend.generate=generation
            for q in (PARA,JA,LONG,NO_TERMS,MISS):
                code,_=b.post("current76/new",{"op_id":uid(),"text":q,"confirm_current_text":True})
                self.assertEqual(code,200)
                self.assertIn("语义候选只表示相关度",captured[-1].system_prompt)
                self.assertIn(GOLD,captured[-1].system_prompt)
            before=len(wire.posts)
            code,_=b.post("current76/new",{"op_id":uid(),"text":"你好","confirm_current_text":True})
            self.assertEqual(code,200);self.assertEqual(len(wire.posts),before)
            self.assertNotIn("语义候选只表示相关度",captured[-1].system_prompt)
            st=s.daily.semantic_overlay.stats()
            self.assertEqual(st["vectors"],2)
            self.assertTrue(status(b,s)["semantic_coverage"]["partial"])
        with persistent_host(self.spec,hostfx.PW,allow_start=True,synthetic_fixture=True,semantic_config=config) as s:
            self.assertEqual(s.daily.semantic_overlay.stats()["vectors"],2)
            b=self.web(s)
            self.assertEqual(b.post("live/private/mode",{"enabled":True})[0],200)
            self.assertEqual(s.daily.semantic_overlay.stats()["vectors"],0)
            self.assertNotIn("semantic_coverage",status(b,s))
