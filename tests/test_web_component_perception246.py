"""Perception authority tests, silent PCM and one generated 8x6 JPEG fixture."""
from base64 import b64decode
from contextlib import contextmanager,nullcontext
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from threading import Thread,Event
from unittest import TestCase
from unittest.mock import patch
from uuid import uuid4
import json,time
from amadeus.web_amf2_runtime import LocalAccess
from amadeus.web_component_perception import (ComponentPerception,ComponentPerceptionHub,ComponentBridgeASR,ComponentLocalASR,
    ComponentLocalVision,jpeg_frame,MEDIA_CONSENT,ASR_MODEL)
from amadeus.web_component_speech import ComponentPresentedLoopbackModel
from amadeus.web_pc_bridge import LocalPCExecutor

OWNER="a"*43
OTHER="b"*43
MODEL="fixture-vision-246"
PCM=b"\0\0"*320
JPEG=b64decode("/9j/4AAQSkZJRgABAQAAAQABAAD/2wBDAAUDBAQEAwUEBAQFBQUGBwwIBwcHBw8LCwkMEQ8SEhEPERETFhwXExQaFRERGCEYGh0dHx8fExciJCIeJBweHx7/2wBDAQUFBQcGBw4ICA4eFBEUHh4eHh4eHh4eHh4eHh4eHh4eHh4eHh4eHh4eHh4eHh4eHh4eHh4eHh4eHh4eHh4eHh7/wAARCAAGAAgDASIAAhEBAxEB/8QAHwAAAQUBAQEBAQEAAAAAAAAAAAECAwQFBgcICQoL/8QAtRAAAgEDAwIEAwUFBAQAAAF9AQIDAAQRBRIhMUEGE1FhByJxFDKBkaEII0KxwRVS0fAkM2JyggkKFhcYGRolJicoKSo0NTY3ODk6Q0RFRkdISUpTVFVWV1hZWmNkZWZnaGlqc3R1dnd4eXqDhIWGh4iJipKTlJWWl5iZmqKjpKWmp6ipqrKztLW2t7i5usLDxMXGx8jJytLT1NXW19jZ2uHi4+Tl5ufo6erx8vP09fb3+Pn6/8QAHwEAAwEBAQEBAQEBAQAAAAAAAAECAwQFBgcICQoL/8QAtREAAgECBAQDBAcFBAQAAQJ3AAECAxEEBSExBhJBUQdhcRMiMoEIFEKRobHBCSMzUvAVYnLRChYkNOEl8RcYGRomJygpKjU2Nzg5OkNERUZHSElKU1RVVldYWVpjZGVmZ2hpanN0dXZ3eHl6goOEhYaHiImKkpOUlZaXmJmaoqOkpaanqKmqsrO0tba3uLm6wsPExcbHyMnK0tPU1dbX2Nna4uPk5ebn6Onq8vP09fb3+Pn6/9oADAMBAAIRAxEAPwDy+iiivpj5k//Z")
def uid():return str(uuid4())


class LocalFixture(LocalPCExecutor):
    def __init__(self):self.calls=[]
    def discover_asr(self):return [ASR_MODEL]
    def run_asr(self,pcm,lang,cancel):
        self.calls.append((len(pcm),lang,cancel.is_set()));return "合成可编辑草稿"


class Metadata(BaseHTTPRequestHandler):
    def log_message(self,*args):pass
    def do_GET(self):self.reply()
    def do_POST(self):self.reply()
    def reply(self):
        s=self.server;raw=self.rfile.read(int(self.headers.get("Content-Length","0")))
        data=json.loads(raw) if raw else None;s.log.append((self.path,data))
        if self.path in ("/api/tags","/api/ps"):
            doc={"models":[{"name":MODEL,"size":1048577,"digest":s.digest,"details":{"format":"gguf"}}]}
        elif self.path=="/api/show":
            doc={"capabilities":["completion","vision"] if s.vision else ["completion"],"model_info":{"general.architecture":"fixture"}}
        elif self.path=="/api/chat":
            doc={"model":MODEL,"done":True,"message":{"role":"assistant","content":json.dumps(
                {"ja":"青い色だね。","zh":"是蓝色的。","face":"joy","motion":"random1"})}}
        else:doc={"error":"unknown"}
        out=json.dumps(doc).encode();self.send_response(200);self.send_header("Content-Length",str(len(out)));self.end_headers();self.wfile.write(out)


@contextmanager
def fake_vision():
    with ThreadingHTTPServer(("127.0.0.1",0),Metadata) as s:
        s.digest="a"*64;s.vision=True;s.log=[]
        t=Thread(target=s.serve_forever,kwargs={"poll_interval":.02},daemon=True);t.start()
        try:
            with patch("amadeus.web_compute._OLLAMA_PORT",s.server_port):yield s
        finally:s.shutdown();t.join(3)


class Perception(TestCase):
    def setUp(self):
        self.access=LocalAccess("pc",nullcontext)
        self.private=LocalAccess("pc",nullcontext,mode="private")
    def packet(self,seq,*,worker="a"*32,asr=True,**extra):
        return dict({"version":1,"instance":worker,"seq":seq,"node_name":"fixture","llm_models":[],
                     "tts_voices":[],"asr_models":[ASR_MODEL] if asr else [],"active":None,"finish":None,"pull":False},**extra)
    def queued(self,hub,f):
        for _ in range(200):
            with hub._lock:
                if hub._jobs:return
            if f.done():self.fail("ASR unexpectedly completed")
            time.sleep(.01)
        self.fail("ASR not queued")
    def test_local_draft_only_and_bounded_pcm(self):
        x=LocalFixture();c=ComponentPerception(asr=ComponentLocalASR(x,"ja"))
        with patch("amadeus.web_component_perception.find_spec",return_value=object()):
            self.assertEqual(c.transcribe(OWNER,PCM,self.access)["text"],"合成可编辑草稿")
            self.assertTrue(c.transcribe(OWNER,PCM,self.private)["draft_only"])
            self.assertEqual(x.calls,[(len(PCM),"ja",False),(len(PCM),"ja",False)])
            for raw in (b"",b"x",b"\0"*(960002)):
                with self.assertRaises(ValueError):c.transcribe(OWNER,raw,self.access)
            self.assertEqual(len(x.calls),2)
    def test_asr_same_instance_only_early_revocation_and_late_result(self):
        h=ComponentPerceptionHub();c=ComponentPerception(asr=ComponentBridgeASR(h))
        h.exchange(self.packet(1))
        with ThreadPoolExecutor(1) as pool:
            f=pool.submit(c.transcribe,OWNER,PCM,self.access);self.queued(h,f)
            self.assertIsNone(h.exchange(self.packet(1,worker="b"*32,pull=True))["job"])
            with self.assertRaises(ValueError):f.result(3)
            f=pool.submit(c.transcribe,OWNER,PCM,self.private);self.queued(h,f)
            job=h.exchange(self.packet(2,worker="b"*32,pull=True))["job"]
            self.assertEqual(job["kind"],"asr");self.assertEqual(b64decode(job["payload"]["pcm_b64"]),PCM)
            c.reset(OWNER)
            h.exchange(self.packet(3,worker="b"*32,active={"id":job["id"],"claim":job["claim"]},
                finish={"result":{"text":"迟到草稿"}}))
            with self.assertRaises(ValueError):f.result(3)
            f=pool.submit(c.transcribe,OWNER,PCM,self.access);self.queued(h,f)
            job=h.exchange(self.packet(4,worker="b"*32,pull=True))["job"]
            h.exchange(self.packet(5,worker="b"*32,active={"id":job["id"],"claim":job["claim"]},
                finish={"result":{"text":"真实协议草稿"}}))
            self.assertEqual(f.result(3)["text"],"真实协议草稿")
        self.assertFalse(h._jobs)
    def test_asr_lease_cancels_on_access_change_and_catalog_revocation(self):
        permitted=True
        @contextmanager
        def guard():
            if not permitted:raise ValueError("access_revoked")
            yield
        h=ComponentPerceptionHub();c=ComponentPerception(asr=ComponentBridgeASR(h));h.exchange(self.packet(1))
        with ThreadPoolExecutor(1) as pool:
            f=pool.submit(c.transcribe,OWNER,PCM,LocalAccess("web",guard))
            self.queued(h,f);permitted=False
            with self.assertRaises(ValueError):f.result(3)
            permitted=True
            f=pool.submit(c.transcribe,OWNER,PCM,self.access);self.queued(h,f)
            self.assertIsNone(h.exchange(self.packet(2,asr=False,pull=True))["job"])
            with self.assertRaises(ValueError):f.result(3)
    def test_baseline_frame_only_and_metadata_rejection(self):
        self.assertEqual(jpeg_frame(JPEG),(8,6))
        for raw in (JPEG+b"more",JPEG[:2]+b"\xff\xe1\0\x04xx"+JPEG[2:],JPEG[:40]):
            with self.assertRaises(ValueError):jpeg_frame(raw)
        marker=JPEG.index(b"\xff\xc0")
        too_wide=JPEG[:marker+7]+b"\x10\0"+JPEG[marker+9:]
        with self.assertRaises(ValueError):jpeg_frame(too_wide)
    def test_one_image_current_only_scope_real_loopback_and_replay(self):
        with fake_vision() as fake:
            v=ComponentLocalVision(ComponentPresentedLoopbackModel(MODEL));c=ComponentPerception(vision=v)
            op=uid()
            with self.assertRaises(ValueError):c.stage(OWNER,op,JPEG,self.access,model=MODEL,consent="none")
            c.stage(OWNER,op,JPEG,self.access,model=MODEL,consent=MEDIA_CONSENT)
            self.assertTrue(c.media_claimed(OWNER,op))
            with self.assertRaises(ValueError):c.ask(OTHER,op,"看图",self.access,model=MODEL)
            with self.assertRaises(ValueError):c.ask(OWNER,op,"看图",self.private,model=MODEL)
            self.assertEqual(c.ask(OWNER,op,"只看图",self.access,model=MODEL),("青い色だね。｜是蓝色的。","joy","random1"))
            chat,=[data for path,data in fake.log if path=="/api/chat"]
            self.assertEqual(len(chat["messages"]),2);self.assertEqual(chat["messages"][1]["content"],"只看图")
            self.assertEqual(b64decode(chat["messages"][1]["images"][0]),JPEG)
            self.assertEqual(chat["options"]["num_ctx"],4096)
            with self.assertRaises(ValueError):c.ask(OWNER,op,"重播",self.access,model=MODEL)
            with self.assertRaises(ValueError):c.stage(OWNER,op,JPEG,self.access,model=MODEL,consent=MEDIA_CONSENT)
            self.assertFalse(c._frames)
    def test_offline_weight_change_expiry_and_cancel_never_post_image(self):
        with fake_vision() as fake:
            now=0
            c=ComponentPerception(vision=ComponentLocalVision(ComponentPresentedLoopbackModel(MODEL)),clock=lambda:now)
            for case in ("weight","expiry","cancel"):
                op=uid();fake.digest="a"*64
                c.stage(OWNER,op,JPEG,self.access,model=MODEL,consent=MEDIA_CONSENT)
                if case=="weight":fake.digest="b"*64
                elif case=="expiry":now+=31;c.sweep([OWNER])
                else:c.cancel_frame(OWNER,op,"normal")
                with self.assertRaises(ValueError):c.ask(OWNER,op,"不可外发",self.access,model=MODEL)
                self.assertTrue(c.media_claimed(OWNER,op))
            self.assertFalse(any(path=="/api/chat" for path,_ in fake.log))
    def test_cancel_pending_stage_during_metadata_before_late_insert(self):
        with fake_vision():
            v=ComponentLocalVision(ComponentPresentedLoopbackModel(MODEL));c=ComponentPerception(vision=v)
            started,done=Event(),Event();ticket=v.ticket
            def slow():started.set();done.wait(3);return ticket()
            v.ticket=slow;op=uid()
            with ThreadPoolExecutor(1) as pool:
                f=pool.submit(c.stage,OWNER,op,JPEG,self.access,model=MODEL,consent=MEDIA_CONSENT)
                try:
                    self.assertTrue(started.wait(2));c.cancel_frame(OWNER,op,"normal")
                finally:done.set()
                with self.assertRaises(ValueError):f.result(3)
            self.assertFalse(c._frames);self.assertTrue(c.media_claimed(OWNER,op))


class DailyPerception(TestCase):
    @classmethod
    def setUpClass(cls):
        from tempfile import TemporaryDirectory
        from amadeus.web_live_preview import _make_ca_and_leaf
        d=cls.enterClassContext(TemporaryDirectory());cls.ca,cls.cert,cls.key=_make_ca_and_leaf(d)
    def host(self,**opts):
        from amadeus.web_component_daily import preview
        return self.enterContext(preview("component-246-fixture-only",self.cert,self.key,**opts))
    def browser(self,s):
        from research.clients.web_amf2_runtime213 import Browser
        b=Browser(s,self.ca)
        self.assertEqual(b.post("login",{"password":"component-246-fixture-only","device_name":"合成感知设备"})[0],200)
        return b
    def request(self,b,path,raw=None,headers=None):
        from contextlib import closing
        from http.client import HTTPSConnection
        h=dict(b.headers)
        if headers:h.update(headers)
        with closing(HTTPSConnection("127.0.0.1",b.server.server_port,context=b.ssl,timeout=10)) as conn:
            conn.request("GET" if raw is None else "POST",path,raw,h);r=conn.getresponse();body=r.read()
            result=json.loads(body) if r.getheader("Content-Type","").startswith("application/json") else body
            return r.status,result,r.getheader("Permissions-Policy"),r.getheader("Content-Security-Policy")
    def asr(self,b,*,consent=True,raw=PCM):
        h={"Content-Type":"application/octet-stream"}
        if consent:h["X-Amadeus-ASR-Consent"]="recognize-current-pcm-draft-only"
        return self.request(b,"/api/live/asr",raw,h)
    def frame(self,b,op,*,private=False,consent=True,raw=JPEG):
        h={"Content-Type":"image/jpeg","X-Amadeus-Op":op,"X-Amadeus-Vision-Lane":"private" if private else "ordinary"}
        if consent:h["X-Amadeus-Perception-Consent"]=MEDIA_CONSENT
        return self.request(b,"/api/live/vision/frame",raw,h)
    def post(self,b,path,data):
        status,out=b.post(path,data);self.assertEqual(status,200,out);return out
    def new(self,b,op,text,*,private=False,media=False):
        d={"op_id":op,"text":text,"confirm_current_text":True}
        if media:d["component_media_only"]=True
        return b.post("live/private/new" if private else "current76/new",d)
    def test_asr_real_https_draft_then_user_edited_text_and_private_leave_no_record(self):
        x=LocalFixture();p=ComponentPerception(asr=ComponentLocalASR(x))
        s=self.host(perception_backend=p);b=self.browser(s)
        with patch("amadeus.web_component_perception.find_spec",return_value=object()):
            status,_,policy,_=self.request(b,"/");self.assertEqual(status,200)
            self.assertEqual(policy,"camera=(), microphone=(self), geolocation=()")
            code,js,*_=self.request(b,"/live.js")
            self.assertEqual(code,200);self.assertIn(b"X-Amadeus-ASR-Consent",js)
            self.assertEqual(self.asr(b,consent=False)[0],403)
            self.assertEqual(self.asr(b,raw=b"x")[0],400)
            status,draft,*_=self.asr(b)
            self.assertEqual(status,200);self.assertTrue(draft["draft_only"])
            self.assertEqual(self.request(b,"/api/state")[1]["messages"],[])
            self.assertEqual(self.new(b,uid(),"本人编辑后的普通文字")[0],200)
            self.assertNotIn(draft["text"],str(self.request(b,"/api/state")[1]))
            self.post(b,"live/private/mode",{"enabled":True})
            self.assertEqual(self.asr(b)[0],200)
            self.assertEqual(self.new(b,uid(),"私密确认文字",private=True)[0],200)
            self.post(b,"live/private/mode",{"enabled":False})
            state=self.request(b,"/api/state")[1]
            self.assertEqual([m["text"] for m in state["messages"] if m["role"]=="user"],["本人编辑后的普通文字"])
            self.assertEqual(len(x.calls),2)
    def test_actual_bridge_asr_http_private_switch_prevents_late_text(self):
        h=ComponentPerceptionHub();s=self.host(perception_backend=ComponentPerception(asr=ComponentBridgeASR(h)))
        b=self.browser(s)
        def packet(seq,**extra):
            return dict({"version":1,"instance":"a"*32,"seq":seq,"node_name":"fixture","llm_models":[],
                         "tts_voices":[],"asr_models":[ASR_MODEL],"active":None,"finish":None,"pull":False},**extra)
        h.exchange(packet(1))
        with ThreadPoolExecutor(1) as pool:
            f=pool.submit(self.asr,b)
            for _ in range(200):
                with h._lock:
                    if h._jobs:break
                time.sleep(.01)
            job=h.exchange(packet(2,pull=True))["job"];self.assertEqual(job["kind"],"asr")
            self.post(b,"live/private/mode",{"enabled":True})
            h.exchange(packet(3,active={"id":job["id"],"claim":job["claim"]},finish={"result":{"text":"迟到ASR"}}))
            code,result,*_=f.result(4);self.assertEqual(code,409);self.assertNotIn("迟到ASR",str(result))
        self.assertFalse(h._jobs);self.assertEqual(self.request(b,"/api/state")[1]["messages"],[])
    def test_current_frame_actual_http_no_history_media_source_or_replay(self):
        with fake_vision() as fake:
            backend=ComponentPresentedLoopbackModel(MODEL);p=ComponentPerception(vision=ComponentLocalVision(backend))
            s=self.host(models=(backend,),perception_backend=p);b=self.browser(s)
            other=self.browser(s)
            _,_,policy,csp=self.request(b,"/")
            self.assertIn("microphone=()",policy);self.assertIn("img-src 'self' data: blob:",csp)
            self.assertIn("media-src blob:",csp)
            code,js,*_=self.request(b,"/live.js");self.assertEqual(code,200);self.assertIn(b"component_media_only",js)
            self.assertTrue(self.request(b,"/api/live/status")[1]["llm_vision"])
            self.assertEqual(self.new(b,uid(),"旧的独立合成聊天")[0],200)
            op=uid()
            self.assertEqual(self.frame(b,op,consent=False)[0],403)
            self.assertEqual(self.frame(b,op)[0],200)
            self.assertEqual(self.new(b,op,"不应暗中降级为普通文字")[0],409)
            fake.log=[]
            code,out=self.new(b,op,"请只看单帧",media=True);self.assertEqual(code,200,out)
            turn=out["turn"];show=self.post(b,"current76/show",{"turn":turn})
            self.assertTrue(show["meta"]["media_ephemeral"]);self.assertTrue(show["meta"]["vision"])
            self.assertEqual(show["meta"]["history_turns"],0)
            self.assertEqual(other.post("current76/show",{"turn":turn})[0],404)
            self.assertEqual(b.post("current76/speak",{"turn":turn,"index":0,"consent":"send-reviewed-japanese-segment-once"})[0],409)
            chat,=[d for route,d in fake.log if route=="/api/chat"];self.assertEqual(len(chat["messages"]),2)
            self.assertEqual(b64decode(chat["messages"][-1]["images"][0]),JPEG)
            self.assertNotIn("旧的独立合成聊天",str(chat))
            self.assertNotIn("请只看单帧",str(self.request(b,"/api/state")[1]))
            self.assertEqual(self.new(b,op,"重放图片",media=True)[0],409)
            self.assertEqual(self.new(b,uid(),"新的普通文字")[0],200)
            self.assertEqual(b.post("current76/show",{"turn":turn})[0],404)
            self.assertNotIn("请只看单帧",str(self.request(b,"/api/state")[1]))
    def test_closed_or_switched_frame_and_private_media_no_write(self):
        with fake_vision() as fake:
            backend=ComponentPresentedLoopbackModel(MODEL);p=ComponentPerception(vision=ComponentLocalVision(backend))
            s=self.host(models=(backend,),perception_backend=p);b=self.browser(s)
            op=uid();self.assertEqual(self.frame(b,op)[0],200)
            fake.digest="b"*64;fake.log=[]
            self.assertEqual(self.new(b,op,"拒绝换权重",media=True)[0],409)
            self.assertFalse(any(route=="/api/chat" for route,_ in fake.log))
            self.assertEqual(self.new(b,op,"勿普通重发")[0],409)
            self.post(b,"live/private/mode",{"enabled":True})
            op=uid();self.assertEqual(self.frame(b,op,private=False)[0],403)
            self.assertEqual(self.frame(b,op,private=True)[0],200)
            code,out=self.new(b,op,"私密问图",private=True,media=True);self.assertEqual(code,200,out)
            show=self.post(b,"live/private/show",{"turn":out["turn"]})
            self.assertTrue(show["meta"]["private"]);self.assertTrue(show["meta"]["media_ephemeral"])
            self.post(b,"live/private/mode",{"enabled":False})
            self.assertEqual(self.request(b,"/api/state")[1]["messages"],[])
