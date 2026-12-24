"""#255 one combined local fixture generation and actual QQ fake-wire receipts."""
from contextlib import contextmanager,nullcontext
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from unittest import TestCase
from uuid import uuid4
import base64,json,struct,time,zlib

from tests import test_web_component_persistent_qq249 as fx
from tests import test_web_component_bridge_model238 as bridgefx
from amadeus.qq_media import _chunk
from amadeus.qq_transport import QQTransport
from amadeus.web_component_persistent_host import persistent_host
from amadeus.web_component_persistent_qq import SyntheticPersistentQQ
from amadeus.web_component_qq_media import QQMediaTurn,QQMediaReceipt
from amadeus.web_amf2_runtime import LocalAccess,LoopbackModel
from amadeus.web_memory_window import CONTEXT_LIMIT
from amadeus.web_component_evidence_reply import ComponentEvidenceReply
from amadeus.web_memory_component_store import ComponentStore

JA="潮風は気持ちいいわ。"
ZH="海风让人心情舒畅。"
BASE={"ja":JA,"zh":ZH,"face":"smile1","motion":"random1"}
BOTH={"voice":True,"sticker_id":"test"}


class AutoMediaTests(TestCase):
    setUpClass=classmethod(fx.PersistentQQTests.setUpClass.__func__)
    setUp=fx.PersistentQQTests.setUp
    voice=fx.PersistentQQTests.voice
    event=fx.PersistentQQTests.event
    web=fx.PersistentQQTests.web
    get_ref=fx.PersistentQQTests.get_ref
    web_state=fx.PersistentQQTests.web_state

    @contextmanager
    def host(self,*,enabled=True,options=BOTH,chooser=None):
        self.generated=[]
        def generate(messages,cancel):
            self.assertFalse(cancel.is_set())
            self.generated.append(messages)
            obj=BASE.copy()
            chosen=chooser(messages) if chooser else options
            if chosen is not None:obj["qq"]=chosen
            return json.dumps(obj,ensure_ascii=False)
        with persistent_host(self.spec,fx.PW,allow_start=True,synthetic_fixture=True) as server:
            gateway=fx.GatewayFixture(self.owner)
            transport=QQTransport(owner_openid=self.owner,app_id="synthetic-app255",
                secret_source=lambda:"synthetic-secret",request=self.wire.request,clock=self.clock,
                live=False,allow_proactive=True)
            qq=SyntheticPersistentQQ(server,self.qq,self.owner,transport=transport,connect=gateway.connect,
                cloud_provider=self.wire.provider,pc_online=lambda:self.online,voice_fixture=self.voice,
                silk_fixture=lambda pcm,rate:fx.SILK,stickers=self.catalog,clock=self.clock,
                enabled=True,proactive=True,automatic_media=enabled,fixture_qq_reply=generate)
            try:yield server,qq,gateway
            finally:qq.close()

    def test_natural_reply_one_generation_two_media_native_source_ack_no_replay(self):
        with self.host() as (s,q,g):
            b=self.web(s)
            self.assertEqual(b.post("current76/new",{"op_id":fx.uid(),"text":"先说说我们的周末","confirm_current_text":True})[0],200)
            self.assertEqual(self.event(q,g,"auto1","你觉得海边怎么样"),"sent_media")
            self.assertEqual(len(self.generated),1)
            messages=self.generated[0]
            system=messages[0]["content"]
            self.assertEqual(system.count("本轮是 QQ 私聊"),1)
            self.assertIn('["test"]',system);self.assertNotIn("test.png",system)
            self.assertIn("我们的周末",str(messages));self.assertEqual(messages[-1]["content"],"你觉得海边怎么样")
            self.assertEqual([m["msg_seq"] for m in self.wire.messages()],[1,2,3])
            self.assertEqual([m["msg_type"] for m in self.wire.messages()],[0,7,7])
            self.assertEqual([m["file_type"] for m in self.wire.uploads()],[3,1])
            self.assertEqual(base64.b64decode(self.wire.uploads()[0]["file_data"]),fx.SILK)
            self.assertEqual(base64.b64decode(self.wire.uploads()[1]["file_data"]),self.catalog.get("test").data)
            self.assertEqual(self.synth,[JA])
            a=self.get_ref(s,"auto1")
            self.assertEqual(q.sources.reply_status(a)["media"],("image","text","voice"))
            self.assertEqual(q.sources.reply_status(a)["heard"],"unproven")
            self.assertNotIn("sticker_id",s.daily.store.read(a,mode="normal"))
            self.assertIn(ZH,str(self.web_state(s,b)))
            self.assertEqual(q.budget.status()["used"],0)
            self.assertFalse(self.wire.cloud)
            count=len(self.wire.messages())
        with self.host() as (s,q,g):
            self.assertEqual(self.event(q,g,"auto1","你觉得海边怎么样"),"empty")
            self.assertEqual(len(self.wire.messages()),count)
            self.assertFalse(self.generated)
            self.assertEqual(q.sources.reply_status(self.get_ref(s,"auto1"))["media"],("image","text","voice"))

    def test_text_missing_invalid_id_and_default_disabled_and_cloud_no_media(self):
        choices=[None,{"voice":False,"sticker_id":"unauthorized"},{"voice":"true","sticker_id":"test"},
                 {"voice":False,"sticker_id":None}]
        with self.host(chooser=lambda _:choices.pop(0)) as (s,q,g):
            for n,prompt in enumerate(["安静聊会儿","给我个陌生表情","普通请求","继续聊聊"]):
                self.assertEqual(self.event(q,g,"text"+str(n),prompt,new=n==0),"sent")
            self.assertFalse(self.wire.uploads())
            self.assertEqual(len(self.generated),4)
            self.assertEqual(self.event(q,g,"cloud","/cloud 合成一次",new=False),"sent")
            self.assertEqual(len(self.generated),4)
            self.assertEqual(q.budget.status()["used"],1)
            self.assertNotIn("sticker_id",json.dumps(self.wire.cloud,ensure_ascii=False))
        with self.host(enabled=False) as (s,q,g):
            self.assertEqual(self.event(q,g,"disabled","聊聊海风"),"sent")
            self.assertFalse(self.generated)
            self.assertFalse(self.wire.uploads())

    def test_persona_revision_changes_after_text_prevents_media(self):
        with self.host() as (s,q,g):
            original=q.transport.send
            def send(*a,**k):
                result=original(*a,**k)
                if k["kind"]=="text":
                    p=s.component_admin.persona;snap=p.snapshot()
                    p.save(snap["rev"],snap["personaId"],"合成更新角色版本")
                return result
            q.transport.send=send
            self.assertEqual(self.event(q,g,"persona","自然对话"),"media_withdrawn")
            self.assertEqual(len(self.generated),1);self.assertEqual(len(self.wire.messages()),1)
            self.assertFalse(self.wire.uploads())
            self.assertEqual(q.sources.reply_status(self.get_ref(s,"persona"))["media"],("text",))

    def test_sticker_byte_change_after_text_no_send(self):
        with self.host(options={"voice":False,"sticker_id":"test"}) as (s,q,g):
            original=q.transport.send
            def send(*a,**k):
                result=original(*a,**k)
                if k["kind"]=="text":
                    png=(b"\x89PNG\r\n\x1a\n"+_chunk(b"IHDR",struct.pack(">IIBBBBB",1,1,8,6,0,0,0))+
                         _chunk(b"IDAT",zlib.compress(b"\0\x99\x88\x77\xff"))+_chunk(b"IEND",b""))
                    (self.catalog._root/"test.png").write_bytes(png)
                return result
            q.transport.send=send
            self.assertEqual(self.event(q,g,"swap","表情测试"),"media_withdrawn")
            self.assertEqual(len(self.generated),1);self.assertEqual(len(self.wire.messages()),1)
            self.assertFalse(self.wire.uploads())

    def test_source_withdraw_after_upload_prevents_late_voice_and_sticker(self):
        with self.host() as (s,q,g):
            original=q.transport.upload
            def upload(*a,**k):
                result=original(*a,**k)
                source=self.get_ref(s,"withdraw","user")
                s.daily.store.withdraw(fx.uid(),"turn",source.operation,mode="normal")
                return result
            q.transport.upload=upload
            self.assertEqual(self.event(q,g,"withdraw","聊聊音乐以外的旅行"),"media_withdrawn")
            self.assertEqual(len(self.generated),1);self.assertEqual(len(self.wire.messages()),1)
            self.assertEqual(len(self.wire.uploads()),1)
            self.assertEqual(q.inbox.counts(),{"done":1})
            self.assertFalse(any(x.operation==_source_op(q,"withdraw") for x in s.daily.store.references("assistant",mode="normal")[1]))

    def test_media_unavailable_after_model_state_change_text_only(self):
        with self.host() as (s,q,g):
            original=q.transport.send
            def send(*a,**k):
                result=original(*a,**k)
                if k["kind"]=="text":s.daily.run.backend.ready=lambda:False
                return result
            q.transport.send=send
            self.assertEqual(self.event(q,g,"weight","普通问候"),"media_withdrawn")
            self.assertEqual(len(self.generated),1);self.assertEqual(len(self.wire.messages()),1)
            self.assertFalse(self.wire.uploads())


def _source_op(q,mid):
    from amadeus.qq_core import _event_op
    return _event_op(q.owner,mid)


class BridgeCombined(TestCase):
    setUp=bridgefx.BridgeModel.setUp
    packet=bridgefx.BridgeModel.packet

    def test_one_guarded_native_pc_job_extra_hint_and_receipt(self):
        self.hub.exchange(self.packet());op=str(uuid4());cancel=Event()
        access=LocalAccess("qq",nullcontext)
        turn=QQMediaTurn(operation=op,runtime=self.runtime,allowed=lambda:True,allow_voice=True)
        with ThreadPoolExecutor(1) as pool:
            future=pool.submit(self.runtime.generate,access,op_id=op,prompt="请聊聊海风",qq_media=turn,cancel=cancel)
            try:
                for _ in range(100):
                    with self.hub._lock:
                        if self.hub._jobs:break
                    if future.done():future.result()
                    time.sleep(.02)
                job=self.hub.exchange(dict(self.packet(),seq=2,pull=True))["job"]
                self.assertEqual(job["kind"],"local_history_llm")
                self.assertEqual(job["payload"]["qq_options"],{"allow_voice":True,"sticker_ids":[]})
                self.assertNotIn("本轮是 QQ 私聊",job["payload"]["messages"][0]["content"])
                result={"answer":JA+"｜"+ZH,"face":"smile1","motion":"random1","qq":{"voice":True,"sticker_id":None}}
                finish={"active":{"id":job["id"],"claim":job["claim"]},"finish":{"result":result}}
                self.assertTrue(self.hub.exchange(dict(self.packet(),seq=3,**finish))["finished"])
                o=future.result(4);r=o["qqMediaReceipt"]
                self.assertIsInstance(r,QQMediaReceipt)
                self.assertTrue(r.permits("voice",runtime=self.runtime))
                self.assertEqual(r.source,o["answer"])
                self.assertFalse(self.hub._jobs)
                self.hub.exchange(dict(self.packet(),seq=4,history_window_weights={self.model:"b"*64}))
                self.assertFalse(r.permits("voice",runtime=self.runtime))
            finally:cancel.set()

    def test_web_cannot_supply_qq_scope(self):
        self.hub.exchange(self.packet());op=str(uuid4())
        scope=QQMediaTurn(operation=op,runtime=self.runtime,allowed=lambda:True,allow_voice=True)
        with self.assertRaisesRegex(ValueError,"trusted_qq_media_required"):
            self.runtime.generate(self.access,op_id=op,prompt="网页伪造",qq_media=scope)
        self.assertFalse(self.hub._jobs)


class DirectCombined(TestCase):
    def test_verified_loopback_exact_single_chat_and_same_budget(self):
        from contextlib import closing
        from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
        from threading import Thread
        from unittest.mock import patch
        from amadeus import web_compute
        from amadeus.web_memory_window import TokenBudget
        model="fixture-qq255";digest="f"*64;calls=[]
        class FakeModel(BaseHTTPRequestHandler):
            def log_message(self,*_):pass
            def answer(self,obj):
                raw=json.dumps(obj,ensure_ascii=False).encode("utf8")
                self.send_response(200);self.send_header("Content-Length",str(len(raw)))
                self.end_headers();self.wfile.write(raw)
            def do_GET(self):
                row={"name":model,"digest":digest,"size":2000000,"details":{"format":"gguf"}}
                if self.path not in ("/api/tags","/api/ps"):raise AssertionError(self.path)
                self.answer({"models":[row]})
            def do_POST(self):
                body=json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                if self.path=="/api/show":
                    self.answer({"capabilities":["completion"],"model_info":{"general.architecture":"fixture"}})
                elif self.path=="/api/chat":
                    calls.append(body)
                    obj={**BASE,"qq":{"voice":True,"sticker_id":None}}
                    self.answer({"done":True,"model":model,"message":{"role":"assistant","content":json.dumps(obj,ensure_ascii=False)}})
                else:raise AssertionError(self.path)
        http=ThreadingHTTPServer(("127.0.0.1",0),FakeModel)
        worker=Thread(target=http.serve_forever,kwargs={"poll_interval":.02},daemon=True);worker.start()
        self.addCleanup(lambda:(http.shutdown(),http.server_close(),worker.join(2)))
        root=Path(self.enterContext(TemporaryDirectory(prefix="amadeus-qq255-loopback-"))).resolve()
        store=ComponentStore.initialize(root/"db",root/"floor",pair=str(uuid4()),node="pc")
        self.addCleanup(store.close)
        # Only the current interpreter's fixed loopback test port is patched;
        # a running Ollama or provider service is never touched.
        with patch.object(web_compute,"_OLLAMA_PORT",http.server_port):
            run=ComponentEvidenceReply(store,LoopbackModel(model),enabled=True)
            access=LocalAccess("qq",nullcontext);op=str(uuid4())
            scope=QQMediaTurn(operation=op,runtime=run,allowed=lambda:True,allow_voice=True)
            out=run.generate(access,op_id=op,prompt="请聊聊海风",qq_media=scope)
            self.assertEqual(len(calls),1)
            request=calls[0];self.assertEqual(request["options"]["num_ctx"],CONTEXT_LIMIT)
            self.assertEqual(request["messages"][0]["content"].count("本轮是 QQ 私聊"),1)
            self.assertEqual(request["messages"][-1]["content"],"请聊聊海风")
            self.assertGreater(run.budget.remaining(request["messages"]),0)
            r=out["qqMediaReceipt"];self.assertTrue(r.permits("voice",runtime=run))
            self.assertEqual(r.source,out["answer"]);self.assertEqual(store.read(r.source,mode="normal"),JA+"｜"+ZH)
            # A normal Web turn against the same adapter is still the original
            # format; media keys returned unsolicited are ignored.
            web=run.generate(LocalAccess("web",nullcontext),op_id=str(uuid4()),prompt="一般网页问题")
            self.assertEqual(len(calls),2)
            self.assertNotIn("本轮是 QQ 私聊",calls[-1]["messages"][0]["content"])
            self.assertNotIn("qqMediaReceipt",web)
            store.withdraw(str(uuid4()),"turn",op,mode="normal")
            self.assertFalse(r.permits("voice",runtime=run))
