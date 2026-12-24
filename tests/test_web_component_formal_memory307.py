"""Actual signed dual gate + formal browser + local synthetic model protocols only."""
import json,os,time
from contextlib import closing
from pathlib import Path
from threading import Thread,Event
from unittest import TestCase
from unittest.mock import patch
from types import SimpleNamespace as NS
from uuid import uuid4
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from tests import test_web_component_formal_dual280 as support
from amadeus import web_component_formal_memory307 as m
from amadeus import web_component_formal_activation as a
from amadeus import web_component_operator_entry as entry
from amadeus.web_amf2_runtime import LoopbackModel
from amadeus.web_component_multilingual_semantic import MultilingualEmbedding
from amadeus.web_memory_component_index import ComponentMemoryIndex
from tools import component_memory_grant307 as ceremony
from research.clients.web_tls_fixture import make_test_pair
from research.clients.web_amf2_runtime213 import Browser

DIGEST="a"*64;WEIGHTS="b"*64
def uid():return str(uuid4())
def flags(**kw):return {k:kw.get(k,False) for k in m.FLAGS}
class Wire:
    """Two resident synthetic GGUFs on a randomly allocated loopback port."""
    def __init__(self):
        self.posts=[];self.block=False;self.entered=Event();self.release=Event();self.weights=WEIGHTS
        owner=self
        class Handler(BaseHTTPRequestHandler):
            def log_message(self,*_):pass
            def reply(self,doc):
                raw=json.dumps(doc).encode();self.send_response(200);self.send_header("Content-Length",str(len(raw)));self.end_headers()
                try:self.wfile.write(raw)
                except OSError:pass
            def do_GET(self):
                rows=[{"name":n,"model":n,"digest":d,"size":2**24,"size_vram":0,"details":{"format":"gguf"}}
                      for n,d in ((m.MODEL,owner.weights),(m.EMBED,DIGEST))]
                self.reply({"models":rows})
            def do_POST(self):
                obj=json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                if self.path=="/api/show":
                    if obj["model"]==m.MODEL:self.reply({"capabilities":["completion"],"model_info":{"general.architecture":"gemma4"},"details":{"format":"gguf"}})
                    else:self.reply({"capabilities":["embedding"],"model_info":{"test.embedding_length":m.DIMS},"details":{"format":"gguf"}})
                elif self.path=="/api/chat":
                    owner.posts.append(("chat",obj))
                    self.reply({"model":m.MODEL,"done":True,"message":{"role":"assistant","content":json.dumps({"ja":"はい、わかった。","zh":"嗯，我知道了。","face":"neutral"})}})
                elif self.path=="/api/embed":
                    owner.posts.append(("embed",obj));owner.entered.set()
                    if owner.block:owner.release.wait(6)
                    self.reply({"model":m.EMBED,"embeddings":[[1]+[0]*(m.DIMS-1) for _ in obj["input"]]})
                else:self.send_error(404)
        self.server=ThreadingHTTPServer(("127.0.0.1",0),Handler);self.worker=Thread(target=self.server.serve_forever,kwargs={"poll_interval":.02},daemon=True);self.worker.start()
    def stop(self):
        self.release.set();self.server.shutdown();self.server.server_close();self.worker.join(3)
class Memory307(TestCase):
    @classmethod
    def setUpClass(cls):
        support.FormalDual280.setUpClass();cls.addClassCleanup(support.FormalDual280.doClassCleanups)
    def setUp(self):
        h=self.h=support.FormalDual280();h.setUp();self.addCleanup(h.doCleanups)
        self.gate=h.boot("pc");h.boot("cloud");srv=h.serve("cloud")
        self.gate.reconcile(srv.server_port,h.lanes["cloud"][1])
        self.wire=Wire();self.addCleanup(self.wire.stop)
        self.f=flags(summary=True,semantic=True)
        self.cfg=NS(digest=h.g["config_sha256"]["pc"],obj={"node":"pc","capabilities":{"llm":{"kind":"pc-local","model":m.MODEL},"memory":self.f}})
        self.p=dict(format=m.FMT,scope="local-pc-ordinary-source-memory",pair=h.pair,epoch=h.epoch,
                    owner=h.e["roles"]["owner"]["authority"],boot_binding=self.gate.binding,config_sha256=self.cfg.digest,
                    model=m.MODEL,weights=WEIGHTS,features=self.f,embedding=dict(model=m.EMBED,digest=DIGEST,dimension=m.DIMS,cpu=True,
                    maintenance=True,source_scope="ordinary-user-agenda-only"),from_ms=h.g["from_ms"],until_ms=h.g["until_ms"])
        self.env=ceremony.sign(h.profile,self.p,h.base/"owner",m.review(self.p),lambda:h.secret)
        self.current=sha(self.env);self.reader=lambda:(self.current,self.env)
        original=MultilingualEmbedding.__init__
        patcher=patch.object(MultilingualEmbedding,"__init__",lambda inst,model,digest,dimension,*,cpu=True,port=11434,timeout=6.0:
                            original(inst,model,digest,dimension,cpu=cpu,port=self.wire.server.server_port,timeout=timeout))
        patcher.start();self.addCleanup(patcher.stop)
    def model(self):
        from amadeus import web_compute
        import inspect
        model=LoopbackModel(m.MODEL)
        # Trusted adapter points at its own synthetic instance. No request to
        # the default 11434: the real local machine is deliberately unused.
        # Keep full metadata identity + parser and HTTP code intact.
        model._backend.base_url="http://127.0.0.1:"+str(self.wire.server.server_port)
        model._backend.port=self.wire.server.server_port
        return model
    def formal(self,model):
        return m.FormalMemory(self.gate,self.h.profile,self.cfg,model,self.h.t/"synthetic-grant.json",read=self.reader)
    def test_installed_fixed_file_default_and_revocation(self):
        from tools import component_control_boot282 as boot
        root=self.h.t/"fixed-control";root.mkdir(mode=0o700)
        path=root/m.GRANT;path.write_text(json.dumps(self.env),encoding="utf8");path.chmod(0o600)
        with patch.object(boot,"_root",return_value=root) as check,patch.object(boot,"admin_owned") as acl:
            off=NS(obj={"node":"cloud","capabilities":{"memory":flags()}},digest="d"*64)
            self.assertIsNone(m.installed(self.gate,self.h.profile,off,self.model()))
            check.assert_not_called();acl.assert_not_called()
            fm=m.installed(self.gate,self.h.profile,self.cfg,self.model());self.addCleanup(fm.close)
            fm.check();acl.assert_called_once_with(path)
            path.unlink()
            with self.assertRaisesRegex(ValueError,"permission_revoked"):fm.check()
            path.write_text(json.dumps(self.env),encoding="utf8")
            with self.assertRaisesRegex(ValueError,"permission_revoked"):fm.check()
        self.assertEqual(self.wire.posts,[])

    def test_grant_shape_signature_scope_and_pin(self):
        self.assertTrue(m.validate_flags(self.cfg.obj))
        self.assertEqual(m.verify(self.gate,self.h.profile,self.cfg,self.env),self.p)
        with self.assertRaises(ValueError):ceremony.sign(self.h.profile,self.p,self.h.base/"owner","f"*64,lambda:self.h.secret)
        for field,value in (("weights","d"*64),("scope","all"),("config_sha256","d"*64)):
            env={**self.env,"payload":{**self.p,field:value}}
            with self.assertRaises(ValueError):m.verify(self.gate,self.h.profile,self.cfg,env)
        for change in ({"node":"cloud"},{"capabilities":{"llm":{"kind":"pc-local","model":"another:1"},"memory":self.f}},
                       {"capabilities":{"llm":{"kind":"pc-local","model":m.MODEL},"memory":flags(token_meter=True)}}):
            with self.assertRaises(ValueError):m.validate_flags({**self.cfg.obj,**change})
        model=self.model()
        with patch.object(model._backend,"history_window_ticket",return_value=WEIGHTS):
            f=self.formal(model);self.assertEqual(model.weights(),WEIGHTS);f.close()
        with patch.object(model._backend,"history_window_ticket",return_value="e"*64):self.assertIsNone(model.weights())
        self.assertEqual(self.wire.posts,[])
    def test_actual_browser_binds_same_native_state_and_idle_projection(self):
        self.wire.block=True
        h=self.h;s=h.stores["pc"];model=self.model()
        # Network guard for test protocol even if a future adapter changes its
        # base URL field. Refuse any port outside our owned synthetic server.
        from amadeus import web_compute
        import http.client
        conn=http.client.HTTPConnection
        def safe(host,port=None,*args,**kw):
            self.assertTrue(host in ("127.0.0.1","localhost") or str(host).startswith("127.0.0.1:"))
            return conn("127.0.0.1",self.wire.server.server_port,*args,**kw)
        with patch.object(web_compute,"HTTPConnection",safe):
            fm=self.formal(model)
            idx=ComponentMemoryIndex.initialize(h.t/"ind.db",s);self.addCleanup(idx.close)
            d=h.t/"browser";d.mkdir(mode=0o700);sc,_=make_test_pair(d)
            cfg=NS(port=0,cert=sc["cert"],key=sc["key"]);pw="temporary-synthetic-browser"
            with entry.internal_browser(cfg,pw,s,idx,h.witness["pc"],self.gate,model,allow_text=True,optional_memory=fm) as server:
                day=server.daily;self.assertIs(day.store,s);self.assertIs(day.semantic_overlay.store,s)
                self.assertIs(day.run.semantic,day.semantic_overlay);self.assertIs(day.run.inference_host,day.idle_summary)
                self.assertIs(day.semantic_maintenance.host,day.idle_summary);self.assertIsNotNone(day.run.summary_orchestrator)
                self.assertEqual(self.wire.posts,[])
                b=Browser(server,sc["ca"]);self.assertEqual(b.post("login",{"password":pw,"device_name":"test"})[0],200)
                status,r=b.post("current76/new",{"op_id":uid(),"text":"普通合成记录，请说你好","confirm_current_text":True})
                self.assertEqual(status,200,r);self.assertEqual(self.wire.posts[0][0],"chat")
                deadline=time.monotonic()+7
                while not self.wire.entered.wait(.05) and time.monotonic()<deadline:pass
                self.assertTrue(self.wire.entered.is_set(),day.semantic_maintenance.status())
                x=next(o for kind,o in self.wire.posts if kind=="embed")
                self.assertEqual(x["options"]["num_gpu"],0);self.assertEqual(x["model"],m.EMBED)
                # Revocation is sticky and preempts future extra work.
                self.current="2"*64
                self.assertTrue(fm.revoked.wait(3))
                deadline=time.monotonic()+4
                while day.idle_summary.status()["running"] and time.monotonic()<deadline:time.sleep(.05)
                self.assertFalse(day.idle_summary.status()["running"])
                self.wire.release.set()
                self.assertEqual(day.semantic_overlay.stats()["vectors"],0)
                self.current=sha(self.env)
                with self.assertRaisesRegex(ValueError,"permission_revoked"):fm.check()
                before=len(self.wire.posts)
                status,_=b.post("current76/new",{"op_id":uid(),"text":"拒绝后的请求","confirm_current_text":True})
                self.assertNotEqual(status,200);self.assertEqual(len(self.wire.posts),before)

def sha(x):return a.digest(x)
