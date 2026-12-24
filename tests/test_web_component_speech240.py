"""#240 actual native source and TLS/WAV protocol, synthetic silence only."""
from base64 import b64encode
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager,nullcontext
from http.client import HTTPSConnection
from http.server import ThreadingHTTPServer,BaseHTTPRequestHandler
from io import BytesIO
import json
from pathlib import Path
import shutil
import subprocess
import secrets
import ssl
from tempfile import TemporaryDirectory
from threading import Event,RLock,Thread
from time import monotonic,sleep
from unittest import TestCase
from uuid import uuid4
import wave

from amadeus import web_voice
from amadeus.web_amf2_runtime import LocalAccess
from amadeus.web_component_evidence_reply import ComponentEvidenceReply
from amadeus.web_component_speech import (
    CONSENT,ComponentSpeech,ComponentVoiceHub,ComponentPCVoice,
    ComponentPresentedBridgeModel,PresentationMailbox,patch_live_js,
)
from amadeus.web_memory_component_store import ComponentStore
from amadeus.web_pc_bridge import PCBridgeHub
from research.clients.web_tls_fixture import make_test_pair

THREE="紙の舟を作りました。青い旗を付けます。風の向きを見ます。｜我做了一只纸船。接着插上蓝旗。最后看看风的方向。"
PCM=bytes(2*160)  # static silence as protocol fixture; never rendered to audio device
WAV=web_voice._wav(16000,PCM)


def token():return secrets.token_urlsafe(20)
def oid():return str(uuid4())


class SpeechFixture:
    def __init__(self):
        self.backend=web_voice.MockVoiceBackend(delay=0)
        self.backend.synthesize=self.synthesize
        self.entered=Event();self.release=Event();self.cancelled=Event()
        self.block=False;self.ignored=False;self.calls=[]
    def synthesize(self,ja,cancel):
        self.calls.append(ja)
        if self.block:
            self.entered.set()
            deadline=monotonic()+5
            while not self.release.wait(.01):
                if cancel.is_set():
                    self.cancelled.set()
                    if not self.ignored:raise ValueError("voice_cancelled")
                if monotonic()>=deadline:raise ValueError("voice_failed")
            if cancel.is_set():self.cancelled.set()
        return WAV


class SpeechTests(TestCase):
    def setUp(self):
        p=Path(self.enterContext(TemporaryDirectory(prefix="amadeus-component-speech240-")));pair=oid()
        self.root=p;self.a=ComponentStore.initialize(p/"a",p/"a.floor",pair=pair,node="pc")
        self.b=ComponentStore.initialize(p/"b",p/"b.floor",pair=pair,node="cloud")
        self.addCleanup(self.a.close);self.addCleanup(self.b.close)
        self.fake=SpeechFixture()
        self.speech=ComponentSpeech(self.a,self.fake.backend,enabled=True)
        self.addCleanup(self.speech.clear)
        self.owner=token();self.other=token();self.turn=token();self.csrf=token()
        self.lanes={self.owner:{"epoch":0,"private":False},self.other:{"epoch":0,"private":False}}
        self.lock=RLock()
        self.src,self.answer=self.a.append_turn(oid(),"合成问题",THREE,context=self.a.freeze([],mode="normal"),mode="normal")
        self.speech.bind(self.owner,self.turn,self.answer,self.access(self.owner),face="smile1",motion="random2")

    def access(self,owner):
        with self.lock:epoch=self.lanes[owner]["epoch"]
        @contextmanager
        def guard():
            with self.lock:
                state=self.lanes.get(owner)
                if not state or state["private"] or state["epoch"]!=epoch:raise ValueError("invalid_speech_session")
                yield
        return LocalAccess("pc",guard)

    def sync(self,f,t):
        at=t.stats(mode="normal")["received"]
        while batch:=f.export(at,mode="normal"):
            at=t.ingest(batch,authenticated_peer=f.node,mode="normal")

    @contextmanager
    def https(self):
        p=self.root/"tls";p.mkdir()
        cfg,_=make_test_pair(p)
        ctx=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER);ctx.minimum_version=ssl.TLSVersion.TLSv1_2
        ctx.load_cert_chain(cfg["cert"],cfg["key"])
        outer=self
        class Handler(BaseHTTPRequestHandler):
            def log_message(self,*_):pass
            def do_POST(self):
                try:
                    owner=self.headers.get("X-Fixture-Owner");csrf=self.headers.get("X-CSRF-Token")
                    if csrf!=outer.csrf or owner not in outer.lanes:raise ValueError("invalid_fixture_auth")
                    d=json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                    access=outer.access(owner)
                    if self.path=="/api/current76/show" and set(d)=={"turn"}:
                        out=outer.speech.show(owner,d["turn"],access);raw=json.dumps(out).encode();mime="application/json"
                    elif self.path=="/api/current76/speak" and set(d)=={"turn","index","consent"}:
                        raw=outer.speech.speak(owner,d["turn"],d["index"],d["consent"],access)
                        with access.guard():outer.speech.show(owner,d["turn"],access)
                        mime="audio/wav"
                    elif self.path=="/api/current76/stop" and set(d)=={"turn"}:
                        with access.guard():out=outer.speech.stop(owner,d["turn"])
                        raw=json.dumps(out).encode();mime="application/json"
                    else:raise ValueError("invalid_fixture_route")
                    code=200
                except (ValueError,KeyError,TypeError):
                    code=409;raw=b'{"error":"not_current_or_invalid"}';mime="application/json"
                self.send_response(code);self.send_header("Content-Type",mime);self.send_header("Content-Length",str(len(raw)))
                self.end_headers();self.wfile.write(raw)
        server=ThreadingHTTPServer(("127.0.0.1",0),Handler)
        server.socket=ctx.wrap_socket(server.socket,server_side=True)
        worker=Thread(target=server.serve_forever,kwargs={"poll_interval":.02},daemon=True);worker.start()
        client_ctx=ssl.create_default_context(cafile=str(cfg["ca"]))
        def request(path,body,owner=None):
            c=HTTPSConnection("127.0.0.1",server.server_port,context=client_ctx,timeout=8)
            try:
                c.request("POST","/api/current76/"+path,json.dumps(body),
                          {"X-Fixture-Owner":owner or outer.owner,"X-CSRF-Token":outer.csrf,"Content-Type":"application/json"})
                r=c.getresponse();return r.status,r.getheader("Content-Type"),r.read()
            finally:c.close()
        try:yield request
        finally:server.shutdown();server.server_close();worker.join(3)

    def _request(self,fn,i,owner=None):
        return fn("speak",{"turn":self.turn,"index":i,"consent":CONSENT},owner)

    def test_https_scope_actual_pcm_order_and_duplicate(self):
        with self.https() as post:
            status,mime,raw=post("show",{"turn":self.turn})
            self.assertEqual(status,200)
            before=json.loads(raw)
            self.assertEqual(before["meta"]["face"],"smile1");self.assertEqual(before["meta"]["motion"],"random2")
            self.assertEqual(len(before["parts"]),3)
            self.assertEqual(self._request(post,0,self.other)[0],409)
            self.assertEqual(self.fake.calls,[])
            for i,p in enumerate(before["parts"]):
                status,mime,raw=self._request(post,i)
                self.assertEqual((status,mime),(200,"audio/wav"))
                self.assertEqual(raw,WAV)
                with wave.open(BytesIO(raw),"rb") as w:
                    self.assertEqual((w.getframerate(),w.getnchannels(),w.getnframes()),(16000,1,160))
                    self.assertEqual(w.readframes(160),PCM)
                seen=json.loads(post("show",{"turn":self.turn})[2])
                self.assertTrue(seen["parts"][i]["used"])
                self.assertEqual(self._request(post,i)[0],409)
            self.assertEqual(self.fake.calls,[p["ja"] for p in before["parts"]])
            self.assertEqual(post("speak",{"turn":self.turn,"index":1,"consent":CONSENT,"source":self.answer.wire()})[0],409)

    def test_https_stop_cancels_inflight_late_pcm_and_pose(self):
        self.fake.block=True;self.fake.ignored=True
        with self.https() as post,ThreadPoolExecutor(max_workers=1) as pool:
            future=pool.submit(self._request,post,0)
            try:
                self.assertTrue(self.fake.entered.wait(3))
                code,_,raw=post("stop",{"turn":self.turn})
                self.assertEqual(code,200);self.assertTrue(json.loads(raw)["stopped"])
                self.assertTrue(self.fake.cancelled.wait(2))
            finally:self.fake.release.set()
            code,mime,raw=future.result(5)
            self.assertEqual(code,409);self.assertNotEqual(mime,"audio/wav")
            self.assertEqual(post("show",{"turn":self.turn})[0],409)
            with self.assertRaisesRegex(ValueError,"not_current"):
                self.speech.bind(self.owner,self.turn,self.answer,self.access(self.owner),face="smile1",motion="random2")

    def test_peer_ancestor_withdraw_cancels_during_synthesis(self):
        old_user,old_answer=self.src,self.answer
        _,dependent=self.a.append_turn(oid(),"后来问了",THREE,context=self.a.freeze([old_answer],mode="normal"),mode="normal")
        new=token();self.speech.bind(self.owner,new,dependent,self.access(self.owner),face="anger",motion="random1")
        self.sync(self.a,self.b);self.fake.block=True;self.fake.ignored=True
        with ThreadPoolExecutor(max_workers=1) as pool:
            work=pool.submit(self.speech.speak,self.owner,new,1,CONSENT,self.access(self.owner))
            try:
                self.assertTrue(self.fake.entered.wait(3))
                self.b.withdraw(oid(),"turn",old_user.operation,mode="normal");self.sync(self.b,self.a)
                self.assertTrue(self.fake.cancelled.wait(2))
            finally:self.fake.release.set()
            with self.assertRaisesRegex(ValueError,"not_current"):work.result(5)
        with self.assertRaisesRegex(ValueError,"not_current"):
            self.speech.show(self.owner,new,self.access(self.owner))

    def test_private_epoch_and_logout_guard(self):
        captured=self.access(self.owner);self.fake.block=True
        with ThreadPoolExecutor(max_workers=1) as pool:
            job=pool.submit(self.speech.speak,self.owner,self.turn,0,CONSENT,captured)
            try:
                self.assertTrue(self.fake.entered.wait(3))
                with self.lock:self.lanes[self.owner]["private"]=True;self.lanes[self.owner]["epoch"]+=1
                self.assertTrue(self.fake.cancelled.wait(2))
            finally:self.fake.release.set()
            with self.assertRaises(ValueError):job.result(5)
        with self.lock:self.lanes[self.owner]["private"]=False
        another=token()
        self.speech.bind(self.owner,another,self.answer,self.access(self.owner),face="bad_face",motion="bad_motion")
        meta=self.speech.show(self.owner,another,self.access(self.owner))["meta"]
        self.assertEqual((meta["face"],meta["motion"]),("neutral","none"))
        self.assertFalse(self.speech.stop(self.owner,self.turn)["stopped"])
        self.lanes.pop(self.owner);self.speech.sweep(self.lanes)
        with self.assertRaises(ValueError):self.speech.show(self.owner,another,captured)

    def test_mailbox_same_op_digest_once_and_source_revoked(self):
        m=PresentationMailbox()
        with m.turn(self.answer.operation):
            m.record(THREE,"shy","random1")
            self.assertEqual(m.take(self.a,self.answer),("shy","random1"))
            with self.assertRaisesRegex(ValueError,"presentation_receipt_unavailable"):m.take(self.a,self.answer)
            with self.assertRaisesRegex(ValueError,"presentation_already_recorded"):m.record(THREE,"shy","random1")
        with m.turn(oid()):
            m.record(THREE,"shy","random1")
            with self.assertRaisesRegex(ValueError,"presentation_receipt_unavailable"):m.take(self.a,self.answer)
        with m.turn(self.answer.operation):
            m.record(THREE,"shy","random1")
            self.a.withdraw(oid(),"turn",self.src.operation,mode="normal")
            with self.assertRaisesRegex(ValueError,"component_source_unavailable"):m.take(self.a,self.answer)

    def packet(self,seq=1,instance="a"*32,**kwargs):
        return {"version":1,"instance":instance,"seq":seq,"node_name":"fixture-pc","llm_models":["fixture-local"],
                "tts_voices":["F1"],"asr_models":[],"active":None,"finish":None,"pull":False,
                "memory_plan_models":["fixture-local"],"history_window_models":["fixture-local"],
                "history_window_weights":{"fixture-local":"a"*64},**kwargs}

    def await_job(self,hub,task):
        end=monotonic()+3
        while monotonic()<end:
            with hub._lock:
                if hub._jobs:return
            if task.done():task.result()
            sleep(.01)
        self.fail("bridge fixture did not queue")

    def test_pinned_pc_voice_does_not_disclose_to_replacement_and_actual_wav(self):
        with self.assertRaisesRegex(ValueError,"verified_component_voice_required"):
            ComponentPCVoice(PCBridgeHub(),"F1")
        hub=ComponentVoiceHub();hub.exchange(self.packet())
        controller=ComponentSpeech(self.a,ComponentPCVoice(hub,"F1"),enabled=True);self.addCleanup(controller.clear)
        controller.bind(self.owner,self.turn,self.answer,self.access(self.owner))
        with ThreadPoolExecutor(max_workers=1) as pool:
            task=pool.submit(controller.speak,self.owner,self.turn,0,CONSENT,self.access(self.owner))
            self.await_job(hub,task)
            self.assertIsNone(hub.exchange(self.packet(instance="b"*32,pull=True))["job"])
            with self.assertRaises(ValueError):task.result(5)
            another=token();controller.bind(self.owner,another,self.answer,self.access(self.owner))
            task=pool.submit(controller.speak,self.owner,another,0,CONSENT,self.access(self.owner))
            self.await_job(hub,task)
            job=hub.exchange(self.packet(seq=2,instance="b"*32,pull=True))["job"]
            self.assertEqual(job["kind"],"tts")
            self.assertEqual(job["payload"]["text"],web_voice.prepare(THREE)[0].ja)
            hub.exchange(self.packet(seq=3,instance="b"*32,active={"id":job["id"],"claim":job["claim"]},
                                     finish={"result":{"wav_b64":b64encode(WAV).decode()}}))
            self.assertEqual(task.result(5),WAV)

    def test_presented_bridge_model_matches_actual_native_commit(self):
        hub=ComponentVoiceHub();hub.exchange(self.packet())
        model=ComponentPresentedBridgeModel(hub,"fixture-local")
        runtime=ComponentEvidenceReply(self.a,model,enabled=True)
        op=oid()
        def generate():
            with model.presentation.turn(op):
                out=runtime.generate(self.access(self.owner),op_id=op,prompt="新问题",recent=[])
                return out,model.presentation.take(self.a,out["answer"])
        with ThreadPoolExecutor(max_workers=1) as pool:
            task=pool.submit(generate);self.await_job(hub,task)
            job=hub.exchange(self.packet(seq=2,pull=True))["job"]
            self.assertEqual(job["kind"],"local_history_llm")
            hub.exchange(self.packet(seq=3,active={"id":job["id"],"claim":job["claim"]},
                    finish={"result":{"answer":THREE,"face":"smile1","motion":"random3"}}))
            result,pose=task.result(5)
        self.assertEqual(pose,("smile1","random3"))
        handle=token()
        self.speech.bind(self.owner,handle,result["answer"],self.access(self.owner),face=pose[0],motion=pose[1])
        self.assertEqual(self.speech.show(self.owner,handle,self.access(self.owner))["meta"]["motion"],"random3")

    def test_disabled_and_live_asset_patch(self):
        d=ComponentSpeech(self.a)
        with self.assertRaisesRegex(ValueError,"voice_unavailable"):
            d.bind(self.owner,self.turn,self.answer,self.access(self.owner))
        original=Path("clients/live_ui/live.js").read_bytes()
        patched=patch_live_js(original)
        self.assertIn(b'"/api/current76/stop"',patched)
        self.assertIn(b"leaseTimer=setTimeout(lease,450)",patched)
        self.assertNotIn(b'"/api/current76/stop"',original)
        self.assertEqual(Path("clients/live_ui/live.js").read_bytes(),original)
        with self.assertRaisesRegex(ValueError,"live_speech_contract_changed"):patch_live_js(patched)
        if node:=shutil.which("node"):
            path=self.root/"patched-live.js";path.write_bytes(patched)
            subprocess.run([node,"--check",str(path)],check=True,capture_output=True,timeout=10)


