"""Actual daily HTTPS using safe local model/PC bridge protocols; no real inference/audio."""
from base64 import b64encode
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing,contextmanager
from http.client import HTTPSConnection
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event,Thread
from unittest import TestCase
from unittest.mock import patch
from uuid import uuid4
import json,time
from amadeus import web_voice
from amadeus.web_component_daily import preview
from amadeus.web_component_speech import (ComponentPresentedLoopbackModel,ComponentPresentedBridgeModel,
    ComponentVoiceHub,ComponentPCVoice,CONSENT)
from amadeus.web_component_external_witness import ComponentExternalWitness
from amadeus.web_live_preview import _make_ca_and_leaf
from research.clients.web_amf2_runtime213 import Browser

MODEL="fixture-local-241"
BRIDGE="fixture-bridge-241"
PASSWORD="fixture-only-component-241"
WAV=web_voice._wav(16000,b"\0\0"*1600)  # silent protocol fixture; never play


def op():return str(uuid4())


class Ollama(BaseHTTPRequestHandler):
    def log_message(self,*a):pass
    def do_GET(self):self.respond()
    def do_POST(self):self.respond()
    def respond(self):
        s=self.server
        raw=self.rfile.read(int(self.headers.get("Content-Length","0")))
        payload=json.loads(raw) if raw else None;s.log.append((self.path,payload))
        if self.path=="/api/tags":
            s.queries+=1
            if s.swap and s.queries>=2:s.digest="b"*64
        if self.path in ("/api/tags","/api/ps"):
            doc={"models":[{"name":MODEL,"size":1048577,"digest":s.digest,"details":{"format":"gguf"}}]
                           if self.path=="/api/tags" or s.resident else []}
        elif self.path=="/api/show":doc={"capabilities":["completion"],"model_info":{"general.architecture":"demo"}}
        elif self.path=="/api/chat":
            doc={"done":True,"model":MODEL,"message":{"role":"assistant","content":json.dumps(
                 {"ja":"そうね。続けよう。","zh":"是啊。继续吧。","face":"shy","motion":"random2"})}}
        else:doc={"error":"unknown"}
        out=json.dumps(doc).encode()
        self.send_response(200);self.send_header("Content-Length",str(len(out)));self.end_headers();self.wfile.write(out)


@contextmanager
def fake_ollama():
    with ThreadingHTTPServer(("127.0.0.1",0),Ollama) as fake:
        fake.resident=True;fake.digest="a"*64;fake.swap=False;fake.queries=0;fake.log=[]
        t=Thread(target=fake.serve_forever,kwargs={"poll_interval":.02},daemon=True);t.start()
        try:
            with patch("amadeus.web_compute._OLLAMA_PORT",fake.server_port):yield fake
        finally:fake.shutdown();t.join(3)


class DailyCompute(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.root=Path(cls.enterClassContext(TemporaryDirectory())).resolve()
        cls.ca,cls.cert,cls.key=_make_ca_and_leaf(cls.root)
    def host(self,**kwargs):
        return self.enterContext(preview(PASSWORD,self.cert,self.key,**kwargs))
    def browser(self,s):
        b=Browser(s,self.ca)
        self.assertEqual(b.post("login",{"password":PASSWORD,"device_name":"合成设备"})[0],200)
        return b
    def request(self,b,path,data=None):
        with closing(HTTPSConnection("127.0.0.1",b.server.server_port,context=b.ssl,timeout=12)) as c:
            c.request("GET" if data is None else "POST",path,None if data is None else json.dumps(data).encode(),b.headers)
            r=c.getresponse();raw=r.read();kind=r.getheader("Content-Type","")
            return r.status,json.loads(raw) if kind.startswith("application/json") else raw,r.getheader("Content-Security-Policy")
    def post(self,b,path,data):
        code,result=b.post(path,data);self.assertEqual(code,200,result);return result
    def new(self,b,prompt):
        return self.post(b,"current76/new",{"op_id":op(),"text":prompt,"confirm_current_text":True})["turn"]
    def speak(self,b,turn,index=0):
        return self.request(b,"/api/current76/speak",{"turn":turn,"index":index,"consent":CONSENT})
    def configure(self,b,model):
        return self.post(b,"live/settings",{"llm":{"provider":"pc_local","model":model,"base_url":"","vision":"off"}})
    def packet(self,seq,*,weight="a"*64,worker="a"*32,old=False,**extra):
        p={"version":1,"instance":worker,"seq":seq,"node_name":"fixture PC","llm_models":[BRIDGE],
           "tts_voices":["F1"],"asr_models":[],"active":None,"finish":None,"pull":False,
           "memory_plan_models":[BRIDGE],"history_window_models":[BRIDGE],"history_window_weights":{BRIDGE:weight}}
        if old:p.pop("history_window_weights")
        return dict(p,**extra)
    def queued(self,hub,f):
        for _ in range(250):
            with hub._lock:
                if hub._jobs:return
            if f.done():self.fail(str(f.result()))
            time.sleep(.02)
        self.fail("bridge not queued")
    def test_local_catalog_weight_gate_with_actual_http_and_no_cloud_fallback(self):
        with fake_ollama() as fake:
            s=self.host(models=(ComponentPresentedLoopbackModel(MODEL),))
            b=self.browser(s)
            self.assertIn(b'id="chat-form"',self.request(b,"/")[1])
            self.assertEqual(self.request(b,"/api/live/settings")[1]["pc"]["llm_models"],[MODEL])
            self.assertEqual(b.post("live/settings",{"llm":{"provider":"pc_local","model":"another","base_url":"https://example.invalid"}})[0],409)
            self.assertEqual(b.post("live/settings",{"llm":{"provider":"cloud","model":"another"}})[0],409)
            for resident,swap in ((False,False),(True,True)):
                fake.resident=resident;fake.swap=swap;fake.queries=0;fake.log=[];fake.digest="a"*64
                status,data=b.post("current76/new",{"op_id":op(),"text":"不可外发的原话","confirm_current_text":True})
                self.assertEqual((status,data["error"]),(409,"verified_local_model_unavailable"))
                self.assertNotIn("不可外发的原话",str(fake.log))
                self.assertFalse(any(route=="/api/chat" for route,_ in fake.log))
            fake.resident=True;fake.swap=False;fake.digest="a"*64;fake.log=[]
            aid=op();self.post(b,"agenda",{"op_id":aid,"title":"独立合成记忆","date":"2027-04-02"})
            turn=self.new(b,"回忆：独立合成记忆")
            p=self.post(b,"current76/show",{"turn":turn})
            self.assertEqual((p["meta"]["face"],p["meta"]["motion"]),("shy","random2"))
            body,=[d for r,d in fake.log if r=="/api/chat"]
            self.assertIn("2027-04-02",body["messages"][0]["content"])
            self.assertEqual(body["options"]["num_ctx"],4096)
            self.post(b,"live/private/mode",{"enabled":True});fake.log=[]
            self.assertEqual(b.post("live/private/new",{"op_id":op(),"text":"私密原话","confirm_current_text":True})[0],409)
            self.assertFalse(fake.log)
    def test_select_bridge_real_hub_protocol_old_weight_missing_switch_and_cancel(self):
        with fake_ollama():
            hub=ComponentVoiceHub()
            s=self.host(models=(ComponentPresentedLoopbackModel(MODEL),ComponentPresentedBridgeModel(hub,BRIDGE)))
            b=self.browser(s);self.configure(b,BRIDGE)
            self.assertEqual(self.request(b,"/api/live/status")[1]["llm_provider"],"pc_local_unavailable")
            hub.exchange(self.packet(1,old=True))
            self.assertEqual(b.post("current76/new",{"op_id":op(),"text":"旧桥不读","confirm_current_text":True})[0],409)
            self.assertFalse(hub._jobs)
            hub.exchange(self.packet(2))
            self.assertIn(BRIDGE,self.request(b,"/api/live/settings")[1]["pc"]["llm_models"])
            with ThreadPoolExecutor(1) as pool:
                f=pool.submit(b.post,"current76/new",{"op_id":op(),"text":"同名换权重拒绝","confirm_current_text":True})
                self.queued(hub,f)
                self.assertIsNone(hub.exchange(self.packet(3,pull=True,weight="b"*64))["job"])
                self.assertEqual(f.result(5)[0],409)
                f=pool.submit(b.post,"current76/new",{"op_id":op(),"text":"切换模型导致队列取消","confirm_current_text":True})
                self.queued(hub,f);self.configure(b,MODEL)
                self.assertEqual(f.result(5)[0],409)
                self.assertIsNone(hub.exchange(self.packet(4,pull=True,weight="b"*64))["job"])
                self.configure(b,BRIDGE)
                f=pool.submit(b.post,"current76/new",{"op_id":op(),"text":"已认证PC回复","confirm_current_text":True})
                self.queued(hub,f);job=hub.exchange(self.packet(5,pull=True,weight="b"*64))["job"]
                self.assertEqual(job["kind"],"local_history_llm");self.assertEqual(job["payload"]["expected_weight"],"b"*64)
                self.assertIn("已认证PC回复",str(job["payload"]["messages"][-1]))
                hub.exchange(self.packet(6,weight="b"*64,active={"id":job["id"],"claim":job["claim"]},
                    finish={"result":{"answer":"そうね。｜是啊。","face":"surprise","motion":"random3"}}))
                status,data=f.result(5);self.assertEqual(status,200,data)
            show=self.post(b,"current76/show",{"turn":data["turn"]})
            self.assertEqual((show["meta"]["face"],show["meta"]["motion"]),("surprise","random3"))
            self.assertEqual(len(s.daily.store.references("user",mode="normal")[1]),1)
    def test_https_speech_receipt_segment_once_and_withdrawal(self):
        with fake_ollama():
            voice=web_voice.MockVoiceBackend()
            seen=[]
            def synth(ja,cancel):seen.append(ja);return WAV
            voice.synthesize=synth
            s=self.host(models=(ComponentPresentedLoopbackModel(MODEL),),voice_backend=voice)
            b=self.browser(s)
            code,js,csp=self.request(b,"/live.js")
            self.assertEqual(code,200);self.assertIn(b'"/api/current76/stop"',js);self.assertIn("media-src blob:",csp)
            aid=op();self.post(b,"agenda",{"op_id":aid,"title":"合成语音日程","date":"2027-03-02"})
            turn=self.new(b,"回忆：合成语音日程")
            before=self.post(b,"current76/show",{"turn":turn})
            self.assertEqual((before["meta"]["face"],before["meta"]["motion"]),("shy","random2"))
            self.assertFalse(before["parts"][0]["used"])
            self.assertEqual(self.speak(b,turn)[:2],(200,WAV))
            self.assertEqual(seen,["そうね。"])
            self.assertTrue(self.post(b,"current76/show",{"turn":turn})["parts"][0]["used"])
            self.assertEqual(self.speak(b,turn)[0],409)
            self.post(b,"delete",{"op_id":op(),"id":aid})
            self.assertEqual(self.speak(b,turn,1)[0],409)
            self.assertEqual(b.post("current76/show",{"turn":turn})[0],409)
            self.assertEqual(seen,["そうね。"])
    def test_bridge_voice_cancel_during_synthesis_no_late_wav_or_private_leak(self):
        hub=ComponentVoiceHub();hub.exchange(self.packet(1))
        s=self.host(models=(ComponentPresentedBridgeModel(hub,BRIDGE),),voice_backend=ComponentPCVoice(hub,"F1"))
        b=self.browser(s)
        with ThreadPoolExecutor(1) as pool:
            f=pool.submit(b.post,"current76/new",{"op_id":op(),"text":"测试朗读取消","confirm_current_text":True})
            self.queued(hub,f);job=hub.exchange(self.packet(2,pull=True))["job"]
            hub.exchange(self.packet(3,active={"id":job["id"],"claim":job["claim"]},
                finish={"result":{"answer":"そうね。｜是啊。","face":"shy2","motion":"none"}}))
            status,data=f.result(5);self.assertEqual(status,200,data);turn=data["turn"]
            f=pool.submit(self.speak,b,turn)
            self.queued(hub,f);job=hub.exchange(self.packet(4,pull=True))["job"]
            self.assertEqual((job["kind"],job["payload"]["text"]),("tts","そうね。"))
            self.post(b,"current76/stop",{"turn":turn})
            hub.exchange(self.packet(5,active={"id":job["id"],"claim":job["claim"]},
                finish={"result":{"wav_b64":b64encode(WAV).decode()}}))
            self.assertEqual(f.result(5)[0],409)
        self.assertEqual(self.speak(b,turn)[0],409)
        self.post(b,"live/private/mode",{"enabled":True})
        self.assertEqual(self.speak(b,turn)[0],409)
        self.assertFalse(hub._jobs)
    def test_capacity_reserve_at_actual_daily_agenda_route_withdrawal_still_works(self):
        from amadeus import web_memory_component_store as native
        s=self.host();b=self.browser(s)
        with patch.object(native,"MAX_EVENTS",12),patch.object(native,"MAX_NODES",12):
            key=op()
            self.post(b,"agenda",{"op_id":key,"title":"待撤回的合成安排","date":"2027-06-01"})
            for i in range(8):
                self.post(b,"agenda",{"op_id":op(),"title":f"其他合成安排{i}","date":"2027-06-01"})
            self.assertEqual(self.request(b,"/api/live/status")[1]["capacity_warning"],"ordinary_stop")
            self.assertEqual(b.post("agenda",{"op_id":op(),"title":"预留边界","date":"2027-06-01"})[0],409)
            self.assertEqual(b.post("current76/new",{"op_id":op(),"text":"预留边界勿发模型","confirm_current_text":True})[0],409)
            self.post(b,"delete",{"op_id":op(),"id":key})
            self.assertFalse(any(x["id"]==key for x in self.request(b,"/api/state")[1]["agenda"]))
    def test_independent_witness_pending_blocks_ordinary_visibility_and_same_operation_recovers(self):
        with fake_ollama():
            pair=op();a=self.host(pair=pair,node="pc",models=(ComponentPresentedLoopbackModel(MODEL),))
            other=self.host(pair=pair,node="cloud")
            path=self.root/(op()+".witness")
            witness=ComponentExternalWitness.initialize(path,(a.daily.store,other.daily.store))
            with a.gate:a.daily.bind_witness(witness)
            b=self.browser(a)
            key=op();self.post(b,"agenda",{"op_id":key,"title":"独立见证撤回","date":"2027-05-01"})
            turn=self.new(b,"回忆：独立见证撤回")
            self.assertEqual(self.request(b,"/api/state")[0],200)
            event=op();witness.reserve_withdrawal(a.daily.store,event,"agenda_subject",key)
            self.assertEqual(self.request(b,"/api/state")[:2],(409,{"error":"external_witness_unavailable"}))
            self.assertEqual(b.post("current76/show",{"turn":turn})[0],409)
            self.assertEqual(b.post("live/memory/query",{"query":"见证"})[0],409)
            # Same trusted operation, not an untrusted bypass; receipt is independently advanced first.
            self.assertTrue(witness.withdraw(a.daily.store,event,"agenda_subject",key)["recorded"])
            self.assertEqual(self.request(b,"/api/state")[1]["agenda"],[])
            self.assertEqual(b.post("current76/show",{"turn":turn})[0],409)
            self.assertEqual(self.request(b,"/api/state")[1]["messages"][0]["role"],"user")
