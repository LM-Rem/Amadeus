"""#229 fake loopback embedding and isolated source fixtures; no real model."""
from contextlib import contextmanager
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread,Event
from unittest import TestCase
from uuid import uuid4

from amadeus.web_amf2_runtime import LocalAccess
from amadeus.web_memory_component_store import ComponentStore
from amadeus.web_memory_component_index import ComponentMemoryIndex
from amadeus.web_memory_semantic import LoopbackEmbedding,LocalSemanticMemory,MAX_EMBED_TEXT_BYTES

MODEL="synthetic-embedding:local"
DIGEST="1"*64
DIM=8
GOLD="玄鸟标片留在第三格。"
OTHER="另一次讨论白松木盒。"
JAPANESE="黒い鳥の記号の保管先"
PARAPHRASE="墨色禽鸟的小标签放在哪"
NEGATIVE="无人提过的餐馆"
MISLEADING="昨天的音乐会门票"
AMBIGUOUS="意图相近但无充分把握"


def v(i):
    return [int(j==i) for j in range(DIM)]


class Fake:
    def __init__(self):
        self.posts=[];self.endpoints=[];self.resident=True;self.capability=True
        self.remote=False;self.digest=DIGEST;self.redirect=False;self.after_embed=False
        self.bad_shape=False;self.fail_embed=False;self.pause=False
        self.entered=Event();self.release=Event()
        self.vectors={GOLD:v(0),OTHER:v(1),JAPANESE:v(0),PARAPHRASE:v(0),
                      NEGATIVE:v(7),MISLEADING:v(0),AMBIGUOUS:[1,1,0,0,0,0,0,0]}
        fake=self
        class Handler(BaseHTTPRequestHandler):
            def log_message(self,*_):pass
            def _send(self,status,payload):
                body=json.dumps(payload).encode("utf8")
                self.send_response(status);self.send_header("Content-Type","application/json")
                self.send_header("Content-Length",str(len(body)));self.end_headers();self.wfile.write(body)
            def do_GET(self):
                fake.endpoints.append(self.path)
                model={"name":MODEL,"model":MODEL,"digest":fake.digest,"size":2**22,"details":{"format":"gguf"}}
                if fake.remote:model["remote_host"]="remote"
                if self.path=="/api/tags":return self._send(200,{"models":[model]})
                if self.path=="/api/ps":return self._send(200,{"models":[model] if fake.resident else []})
                self._send(404,{})
            def do_POST(self):
                fake.endpoints.append(self.path)
                data=json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                if self.path=="/api/show":
                    return self._send(200,{"capabilities":["embedding"] if fake.capability else ["completion"],
                              "details":{"format":"gguf"},"model_info":{"test.embedding_length":DIM}})
                if self.path!="/api/embed":return self._send(404,{})
                fake.posts.append(data)
                if fake.pause:
                    fake.entered.set()
                    if not fake.release.wait(5):return self._send(503,{})
                if fake.after_embed:fake.digest="2"*64
                if fake.redirect:return self._send(302,{})
                if fake.fail_embed:return self._send(503,{})
                vectors=[fake.vectors.get(x,v(4)) for x in data["input"]]
                if fake.bad_shape:vectors=[["not-a-vector"]]
                return self._send(200,{"model":MODEL,"embeddings":vectors})
        self.server=ThreadingHTTPServer(("127.0.0.1",0),Handler)
        self.thread=Thread(target=self.server.serve_forever,daemon=True);self.thread.start()
    def stop(self):
        self.server.shutdown();self.server.server_close();self.thread.join(timeout=5)


class SemanticTests(TestCase):
    def setUp(self):
        self.root=Path(self.enterContext(TemporaryDirectory(prefix="amadeus-semantic-229-")))
        self.pair=str(uuid4())
        self.a=ComponentStore.initialize(self.root/"a",self.root/"a.floor",pair=self.pair,node="cloud");self.addCleanup(self.a.close)
        self.b=ComponentStore.initialize(self.root/"b",self.root/"b.floor",pair=self.pair,node="pc");self.addCleanup(self.b.close)
        self.idx=ComponentMemoryIndex.initialize(self.root/"lexical",self.a);self.addCleanup(self.idx.close)
        self.fake=Fake();self.addCleanup(self.fake.stop)
        self.allowed=True
        @contextmanager
        def gate():
            if not self.allowed:raise ValueError("access_revoked")
            yield
        self.access=LocalAccess("web",gate)
        self.backend=LoopbackEmbedding(MODEL,DIGEST,DIM,port=self.fake.server.server_port)
        self.sem=LocalSemanticMemory(self.a,self.idx,self.backend,indexed_roles=("user","agenda","assistant"));self.addCleanup(self.sem.clear)
        self.gold,_=self.turn(GOLD)
        self.other,_=self.turn(OTHER)

    def turn(self,u,a="合成的答复。",store=None):
        s=store or self.a
        return s.append_turn(str(uuid4()),u,a,context=s.freeze([],mode="normal"),mode="normal")

    def enable(self):self.sem.configure(True,self.access)

    def build(self):
        for i in range(10):
            result=self.sem.build_step(self.access,batch=2)
            if result["complete"]:return result
        raise AssertionError("fixture_not_finished")

    def find(self,q,**kwargs):
        return self.sem.retrieve(q,self.access,**kwargs)

    def test_disabled_and_no_automatic_model_start(self):
        self.assertEqual(self.find("玄鸟标片").refs,(self.gold,))
        self.assertEqual(self.find(JAPANESE).fallback,"disabled")
        self.assertEqual(self.sem.build_step(self.access)["fallback"],"disabled")
        self.assertEqual(self.fake.endpoints,[])
        self.enable()
        self.assertEqual(self.find(JAPANESE).fallback,"unindexed_or_generic")
        self.assertEqual(self.fake.endpoints,[])

    def test_semantic_disjoint_and_bilingual_separate_candidate_default(self):
        self.enable();st=self.build()
        self.assertEqual(st["vectors"],4);self.assertEqual(st["vectorBytes"],4*DIM)
        self.assertTrue(all(m["truncate"] is False and len(m["input"])<=2 for m in self.fake.posts))
        for q in (JAPANESE,PARAPHRASE):
            r=self.find(q)
            self.assertFalse(r.refs);self.assertFalse(r.lexical_refs)
            self.assertEqual(tuple(c.ref for c in r.semantic_candidates),(self.gold,))
            selected=self.find(q,include_semantic_only=True)
            self.assertEqual(selected.refs,(self.gold,));self.assertEqual(selected.semantic_only,(self.gold,))
            self.assertEqual(self.a.freeze(selected.refs,mode="normal",revision=selected.revision).records[0][1],GOLD)
        before=len(self.fake.posts)
        self.assertFalse(self.find("你好！").refs)
        self.assertEqual(len(self.fake.posts),before)
        for q in (NEGATIVE,AMBIGUOUS):
            self.assertFalse(self.find(q,include_semantic_only=True).refs)
        # A deliberately deceptive vector is not a factual proof. Default
        # generation evidence abstains even when a vector is exactly identical.
        false=self.find(MISLEADING)
        self.assertEqual(false.semantic_candidates[0].ref,self.gold)
        self.assertFalse(false.refs)

    def test_stale_peer_withdraw_and_no_revived_candidate(self):
        self.enable();self.build()
        r=self.find(JAPANESE,include_semantic_only=True)
        self.b.ingest(self.a.export(mode="normal"),authenticated_peer="cloud",mode="normal")
        self.b.withdraw(str(uuid4()),"turn",self.gold.operation,mode="normal")
        self.a.ingest(self.b.export(mode="normal"),authenticated_peer="pc",mode="normal")
        recalled=self.find(JAPANESE,include_semantic_only=True)
        self.assertFalse(recalled.refs);self.assertFalse(recalled.semantic_candidates)
        self.assertLess(self.sem.stats()["vectors"],4)
        with self.assertRaisesRegex(ValueError,"stale_component_context"):
            self.a.freeze(r.refs,mode="normal",revision=r.revision)

    def test_local_identity_residency_capabilities_and_error_fallback(self):
        self.enable()
        for attr,value in (("resident",False),("capability",False),("remote",True),("digest","2"*64)):
            previous=getattr(self.fake,attr);setattr(self.fake,attr,value)
            result=self.sem.build_step(self.access)
            self.assertEqual(result["fallback"],"local_unavailable")
            self.assertFalse(self.fake.posts);setattr(self.fake,attr,previous)
        self.build()
        for attr in ("fail_embed","bad_shape","redirect"):
            setattr(self.fake,attr,True)
            count=len(self.fake.posts)
            r=self.find("玄鸟标片")
            self.assertEqual(r.refs,(self.gold,));self.assertEqual(r.fallback,"local_unavailable")
            self.assertEqual(len(self.fake.posts),count+1)
            self.assertEqual(self.sem.stats()["vectors"],0)
            setattr(self.fake,attr,False);self.build()
        self.fake.after_embed=True
        r=self.find("玄鸟标片")
        self.assertEqual(r.fallback,"local_unavailable")
        self.assertEqual(r.refs,(self.gold,))
        self.assertEqual(self.sem.stats()["vectors"],0)

    def test_clear_authorization_private_and_sized_vectors(self):
        self.enable();self.build()
        self.allowed=False;before=len(self.fake.posts)
        with self.assertRaisesRegex(ValueError,"access_revoked"):self.find(JAPANESE)
        self.assertEqual(len(self.fake.posts),before);self.assertEqual(self.sem.stats()["vectors"],0)
        self.allowed=True
        self.build()
        bad=LocalAccess("web",self.access.guard,mode="private")
        with self.assertRaisesRegex(ValueError,"ordinary_local_semantic_only"):
            self.sem.retrieve(PARAPHRASE,bad)
        self.assertEqual(self.sem.stats()["vectors"],0)
        self.sem.configure(False,self.access);self.assertEqual(self.sem.stats()["vectors"],0)
        self.turn("甲"*(MAX_EMBED_TEXT_BYTES//3+1))
        self.enable();self.build()
        self.assertGreater(self.sem.stats()["skippedTooLong"],0)
        self.assertTrue(all(len(t.encode("utf8"))<=MAX_EMBED_TEXT_BYTES for m in self.fake.posts for t in m["input"]))
        before=len(self.fake.posts);cancel=Event();cancel.set()
        with self.assertRaisesRegex(ValueError,"embedding_cancelled"):
            self.sem.retrieve(JAPANESE,self.access,cancel=cancel)
        self.assertEqual(len(self.fake.posts),before)

    def test_incremental_add_reuses_current_vectors_and_cap(self):
        self.enable();self.build();old=len(self.fake.posts)
        newest,_=self.turn("新来的合成物品。")
        for i in range(10):
            r=self.sem.build_step(self.access)
            if r["complete"]:break
        new_texts=[t for p in self.fake.posts[old:] for t in p["input"]]
        self.assertEqual(len(new_texts),2);self.assertIn("新来的合成物品。",new_texts)
        self.assertEqual(self.sem.stats()["vectors"],6)
        tiny=LocalSemanticMemory(self.a,self.idx,self.backend,enabled=True,max_vectors=1)
        self.addCleanup(tiny.clear)
        self.assertEqual(tiny.build_step(self.access)["vectors"],1)
        before=len(self.fake.posts)
        self.assertEqual(tiny.build_step(self.access)["added"],0)
        self.assertEqual(len(self.fake.posts),before)
        self.assertTrue(tiny.retrieve(JAPANESE,self.access).partial)

    def test_vector_success_does_not_prove_current_date_or_assistant_user(self):
        # Only eligible exact current agenda leaves; a retired date is never embedded again.
        subject=str(uuid4());a0=self.a.append_agenda(subject,str(uuid4()),"初定二月十四日",mode="normal")
        self.fake.vectors["初定二月十四日"]=v(3)
        self.enable();self.build()
        self.a.append_agenda(subject,str(uuid4()),"改到二月十六日",mode="normal")
        self.fake.vectors["核对初定日期"]=v(3)
        self.assertFalse(self.find("核对初定日期",roles=("agenda",),include_semantic_only=True).refs)
        with self.assertRaisesRegex(ValueError,"component_source_unavailable"):
            self.a.freeze([a0],mode="normal")

    def test_inflight_source_snapshot_another_reader_and_post_withdraw(self):
        self.enable();self.build()
        second=ComponentStore(self.a.path,self.a.floor,pair=self.pair,node="cloud")
        self.addCleanup(second.close)
        self.fake.pause=True;writer_entered=Event()
        def erase():
            writer_entered.set()
            return second.withdraw(str(uuid4()),"turn",self.gold.operation,mode="normal")
        with ThreadPoolExecutor(max_workers=2) as pool:
            query=pool.submit(self.find,JAPANESE,include_semantic_only=True)
            try:
                self.assertTrue(self.fake.entered.wait(5))
                write=pool.submit(erase);self.assertTrue(writer_entered.wait(5))
            finally:self.fake.pause=False;self.fake.release.set()
            result=query.result(timeout=10)
            write.result(timeout=10)
        # This receipt was issued from the pre-withdraw authorized snapshot,
        # never a post-withdraw claim. Any later source use fails closed.
        self.assertEqual(result.semantic_only,(self.gold,))
        with self.assertRaisesRegex(ValueError,"stale_component_context"):
            self.a.freeze(result.refs,mode="normal",revision=result.revision)
        self.assertFalse(self.find(JAPANESE,include_semantic_only=True).refs)

    def test_embedding_roles_default_excludes_assistant_content(self):
        scoped=LocalSemanticMemory(self.a,self.idx,self.backend,enabled=True)
        self.addCleanup(scoped.clear)
        for _ in range(8):
            result=scoped.build_step(self.access)
            if result["complete"]:break
        self.assertTrue(result["complete"]);self.assertEqual(result["vectors"],2)
        self.assertEqual(result["indexedRoles"],("user","agenda"))
        self.assertEqual({t for p in self.fake.posts for t in p["input"]},{GOLD,OTHER})
        n=len(self.fake.posts)
        found=scoped.retrieve("合成的答复",self.access,roles=("assistant",))
        self.assertEqual(found.fallback,"unindexed_role")
        self.assertEqual(len(self.fake.posts),n)
