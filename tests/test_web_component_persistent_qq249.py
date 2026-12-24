"""#249 real local HTTP/TLS + actual QQ parser/gateway/inbox protocol, fake platform only."""
from contextlib import contextmanager,closing
from datetime import datetime,timezone,timedelta
from http.client import HTTPConnection,HTTPSConnection
from http.server import ThreadingHTTPServer,BaseHTTPRequestHandler
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event,Thread
from unittest import TestCase
from uuid import uuid4
import base64,json,os,struct,time,zlib

from amadeus import web_voice
from amadeus.qq_channel import QQInbox
from amadeus.qq_core import QQConversation,_event_op
from amadeus.qq_cloud_budget import DailyQQCloudBudget
from amadeus.qq_proactive import QQProactiveOutbox,Policy
from amadeus.qq_transport import QQTransport
from amadeus.qq_media import StickerCatalog,_chunk
from amadeus.web_memory_component_store import ComponentStore
from amadeus.web_memory_component_index import ComponentMemoryIndex
from amadeus.web_component_external_witness import ComponentExternalWitness
from amadeus.web_component_persistent_host import NodeSpec,persistent_host,MARKER,FORMAT
from amadeus.web_component_persistent_qq import SyntheticPersistentQQ,MARKER as QQ_MARKER
from research.clients.web_tls_fixture import make_test_pair
from research.clients.web_amf2_runtime213 import Browser

PW="synthetic-qq249-long-password"
MODEL="qwen-flash"
WORK="llm-qq249"
HOST=WORK+".cn-beijing.maas.aliyuncs.com"
ROUTE="/compatible-mode/v1/chat/completions"
PCM=web_voice._wav(16000,bytes(320))  # protocol silence only
SILK=b"\x02#!SILK_V3"+struct.pack("<H",1)+b"\0"   # fake codec envelope, not playable voice


def uid():return str(uuid4())
def protected(p):
    if os.name=="posix":p.chmod(0o600)


class FakeHTTP:
    def __init__(self,owner):
        self.owner=owner;self.calls=[];self.cloud=[];self.unknown=False
        self.upload_hook=None
        here=self
        class Handler(BaseHTTPRequestHandler):
            def log_message(self,*_):pass
            def answer(self,status,obj):
                body=json.dumps(obj,ensure_ascii=False).encode("utf8")
                self.send_response(status);self.send_header("Content-Type","application/json")
                self.send_header("Content-Length",str(len(body)));self.end_headers();self.wfile.write(body)
            def do_GET(self):
                here.calls.append(("GET",self.path,None))
                if self.path=="/gateway":return self.answer(200,{"url":"wss://api.sgroup.qq.com/websocket"})
                return self.answer(404,{})
            def do_POST(self):
                data=json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                here.calls.append(("POST",self.path,data))
                if self.path=="/app/getAppAccessToken":
                    return self.answer(200,{"access_token":"synthetic-token","expires_in":"100"})
                if self.path==f"/v2/users/{here.owner}/files":
                    if here.upload_hook:here.upload_hook()
                    return self.answer(200,{"file_info":"synthetic-file-handle"})
                if self.path==f"/v2/users/{here.owner}/messages":
                    if here.unknown:return self.answer(500,{})
                    return self.answer(200,{"id":"fixture-msg-"+str(len(here.calls))})
                if self.path=="/fixture-cloud":
                    here.cloud.append(data)
                    return self.answer(200,{"model":data["model"],"object":"chat.completion","choices":[{"index":0,
                        "finish_reason":"stop","message":{"role":"assistant","content":json.dumps({"ja":"はい。","zh":"合成云端回复。"},ensure_ascii=False)}}]})
                return self.answer(404,{})
        self.server=ThreadingHTTPServer(("127.0.0.1",0),Handler)
        self.worker=Thread(target=self.server.serve_forever,kwargs={"poll_interval":.02},daemon=True);self.worker.start()
    def stop(self):
        self.server.shutdown();self.server.server_close();self.worker.join(3)
    def request(self,method,path,headers,body):
        with closing(HTTPConnection("127.0.0.1",self.server.server_port,timeout=4)) as c:
            c.request(method,path,None if body is None else json.dumps(body,ensure_ascii=False).encode(),headers)
            r=c.getresponse();return r.status,dict(r.getheaders()),json.loads(r.read())
    def provider(self,host,path,body,event,before_post):
        if (host,path)!=(HOST,ROUTE):raise AssertionError("unexpected synthetic cloud route")
        before_post()
        status,_,obj=self.request("POST","/fixture-cloud",{"Content-Type":"application/json"},json.loads(body))
        if status!=200:raise ValueError("synthetic provider failed")
        return json.dumps(obj,ensure_ascii=False).encode()
    def messages(self):return [d for m,p,d in self.calls if p.endswith("/messages")]
    def uploads(self):return [d for m,p,d in self.calls if p.endswith("/files")]


class GatewayFixture:
    """Inject frames into actual QQGateway handshake/parser, not real WebSocket."""
    def __init__(self,owner):
        self.owner=owner;self.frames=[];self.writes=[];self.closed=False;self.stop=None;self.seq=1;self.ready=False
    def prepare(self,mid,text,new=True):
        self.stop=Event();self.closed=False
        hello={"op":10,"d":{"heartbeat_interval":2000}}
        if new:
            self.seq=1;ready={"op":0,"s":self.seq,"t":"READY","d":{"session_id":"synthetic-session"}}
        else:
            self.seq+=1;ready={"op":0,"s":self.seq,"t":"RESUMED","d":{}}
        self.seq+=1
        event={"op":0,"s":self.seq,"t":"C2C_MESSAGE_CREATE","d":{"author":{"user_openid":self.owner},
            "id":mid,"content":text,"timestamp":datetime.now(timezone.utc).isoformat()}}
        self.frames=[hello,ready,event];return self.stop
    def connect(self,url):
        if url!="wss://api.sgroup.qq.com/websocket":raise AssertionError("unexpected fake gateway URL")
        return self
    def read(self,timeout):
        if self.frames:return self.frames.pop(0)
        self.stop.set();return None
    def write(self,x):self.writes.append(x)
    def close(self):self.closed=True


class PersistentQQTests(TestCase):
    @classmethod
    def setUpClass(cls):
        root=Path(cls.enterClassContext(TemporaryDirectory(prefix="amadeus-qq249-certs-")))
        cfg,_=make_test_pair(root);cls.cert,cls.key,cls.ca=cfg["cert"],cfg["key"],cfg["ca"];protected(cls.key)
    def setUp(self):
        self.root=Path(self.enterContext(TemporaryDirectory(prefix="amadeus-qq249-"))).resolve()
        self.pair=uid();self.owner="synthetic-owner-249";self.state=self.root/"daily"
        self.floor_dir=self.root/"floor";self.witness_dir=self.root/"witness";self.qq=self.root/"qq-fixture"
        for p in (self.state,self.floor_dir,self.witness_dir,self.qq):p.mkdir(mode=0o700)
        (self.state/"admin").mkdir(mode=0o700)
        data=self.state/"native.db";floor=self.floor_dir/"native.floor";w=self.witness_dir/"paired"
        a=ComponentStore.initialize(data,floor,pair=self.pair,node="cloud")
        peer=ComponentStore.initialize(self.root/"peer",self.root/"peer.floor",pair=self.pair,node="pc")
        try:
            i=ComponentMemoryIndex.initialize(self.state/"search.db",a);i.close()
            ComponentExternalWitness.initialize(w,[a,peer])
        finally:a.close();peer.close()
        marker=self.state/MARKER;marker.write_text(json.dumps({"format":FORMAT,"pair":self.pair,"node":"cloud","purpose":"synthetic-fixture"}))
        for p in (data,floor,w,self.state/"search.db",marker):protected(p)
        self.spec=NodeSpec(self.state,floor,w,self.cert,self.key,self.pair,"cloud")
        qmarker=self.qq/QQ_MARKER;qmarker.write_text(json.dumps({"pair":self.pair,"node":"cloud","owner":self.owner,"purpose":"synthetic-only"}))
        QQInbox.initialize(self.qq/"inbox",self.owner)
        QQConversation.initialize(self.qq/"receipts",owner_id=self.owner)
        policy=Policy(daily_cap=16,quiet_start=None,quiet_end=None,cooldown_seconds=0)
        out=QQProactiveOutbox(self.qq/"outbox",self.owner,policy=policy);out.set_enabled(self.owner,True)
        DailyQQCloudBudget.initialize(self.qq/"budget",self.owner,MODEL,WORK,16)
        for p in (qmarker,*(self.qq/k for k in ("inbox","receipts","outbox","budget"))):protected(p)
        stickers=self.qq/"qq-stickers";stickers.mkdir(mode=0o700)
        png=b"\x89PNG\r\n\x1a\n"+_chunk(b"IHDR",struct.pack(">IIBBBBB",1,1,8,6,0,0,0))+_chunk(b"IDAT",zlib.compress(b"\0\x11\x22\x33\xff"))+_chunk(b"IEND",b"")
        (stickers/"test.png").write_bytes(png)
        self.catalog=StickerCatalog(stickers,{"test":"test.png"})
        self.wire=FakeHTTP(self.owner);self.addCleanup(self.wire.stop)
        self.online=True;self.synth=[];self.now=time.time();self.origin=self.now
        # Native source timestamps use wall time. A frozen initial second can
        # become >1s old before an event under parallel suites/WSL load.
        self.clock=lambda:time.time()+(self.now-self.origin)
    def voice(self,text,cancel,*,pc_only):
        self.assertTrue(pc_only);self.assertFalse(cancel.is_set());self.synth.append(text);return PCM
    @contextmanager
    def host(self,cloud=True):
        with persistent_host(self.spec,PW,allow_start=True,synthetic_fixture=True) as server:
            gateway=GatewayFixture(self.owner)
            transport=QQTransport(owner_openid=self.owner,app_id="synthetic-app249",secret_source=lambda:"synthetic-secret",
                                  request=self.wire.request,clock=self.clock,live=False,allow_proactive=True)
            qq=SyntheticPersistentQQ(server,self.qq,self.owner,transport=transport,connect=gateway.connect,
                    cloud_provider=self.wire.provider if cloud else None,pc_online=lambda:self.online,
                    voice_fixture=self.voice,silk_fixture=lambda pcm,rate:SILK,stickers=self.catalog,
                    clock=self.clock,enabled=True,proactive=True)
            try:yield server,qq,gateway
            finally:qq.close()
    def event(self,q,g,mid,text,*,new=True):
        stop=g.prepare(mid,text,new)
        q.run_gateway(stop)
        self.assertTrue(g.closed)
        return q.process_once()
    def web(self,s):
        b=Browser(s,self.ca);self.assertEqual(b.post("login",{"password":PW,"device_name":"合成Web"})[0],200)
        return b
    def web_state(self,s,b):
        with closing(HTTPSConnection("127.0.0.1",s.server_port,context=b.ssl,timeout=5)) as c:
            c.request("GET","/api/state",headers=b.headers);r=c.getresponse();self.assertEqual(r.status,200)
            return json.loads(r.read())
    def get_ref(self,server,mid,kind="assistant"):
        r=server.daily.store.references(kind,mode="normal")[1]
        return next(x for x in r if x.operation==_event_op(self.owner,mid))

    def test_gateway_actual_http_shared_history_media_and_restart_dedup(self):
        with self.host() as (s,q,g):
            b=self.web(s)
            self.assertEqual(b.post("current76/new",{"op_id":uid(),"text":"Web合成历史先保存","confirm_current_text":True})[0],200)
            self.assertEqual(b.post("admin/unlock",{"password":PW})[0],200)
            persona=b.post("admin/persona",{"action":"get"})[1]
            code,_=b.post("admin/persona",{"action":"save","expectedRev":persona["rev"],"personaId":persona["personaId"],"instructions":"合成统一人格标记"})
            self.assertEqual(code,200)
            original=s.daily.run.backend.generate;captured=[]
            def capture(ctx,prompt,cancel):
                captured.append(ctx);return original(ctx,prompt,cancel)
            s.daily.run.backend.generate=capture
            self.assertEqual(self.event(q,g,"text1","普通QQ合成消息"),"sent")
            self.assertIn("Web合成历史先保存",repr(captured[-1].history_messages))
            self.assertIn("合成统一人格标记",captured[-1].system_prompt)
            self.assertIn("普通QQ合成消息",str(self.web_state(s,b)))
            self.assertEqual(self.event(q,g,"voice1","/voice 试音",new=False),"sent_media")
            self.assertTrue(self.synth);self.assertEqual(self.wire.uploads()[-1]["file_type"],3)
            self.assertEqual(base64.b64decode(self.wire.uploads()[-1]["file_data"]),SILK)
            self.assertEqual(self.wire.messages()[-1]["msg_type"],7);self.assertEqual(self.wire.messages()[-1]["msg_seq"],2)
            self.assertEqual(self.wire.messages()[-1]["msg_id"],"voice1")
            status=q.sources.reply_status(self.get_ref(s,"voice1"))
            self.assertEqual(status["transport"],"platform_accepted");self.assertEqual(status["heard"],"unproven")
            self.assertEqual(self.event(q,g,"img1","/sticker test 合成表情",new=False),"sent_media")
            self.assertEqual(self.wire.uploads()[-1]["file_type"],1)
            self.assertEqual(self.wire.messages()[-1]["msg_seq"],2)
            self.assertIn(2,[x["op"] for x in g.writes]);self.assertIn(6,[x["op"] for x in g.writes])
            count=len(self.wire.messages())
        # New actual host instance, same protected native memory and prior
        # owner-bound inbox/receipt/outbox, no regeneration or media replay.
        with self.host() as (s,q,g):
            self.assertEqual(self.event(q,g,"voice1","/voice 试音"),"empty")
            self.assertEqual(len(self.wire.messages()),count)
            b=self.web(s);self.assertIn("普通QQ合成消息",str(self.web_state(s,b)))
            self.assertEqual(q.inbox.counts(),{"done":3})

    def test_current_only_cloud_cap_and_unknown_not_repeated(self):
        budget=DailyQQCloudBudget(self.qq/"budget",self.owner)
        for i in range(14):budget.debit("old:spent-"+str(i),MODEL,HOST,ROUTE)
        with self.host() as (s,q,g):
            b=self.web(s);b.post("current76/new",{"op_id":uid(),"text":"PRIVATE_OLD_WEB_SYNTHETIC","confirm_current_text":True})
            self.assertEqual(self.event(q,g,"c1","/cloud 当前问题"),"sent")
            self.assertEqual(q.budget.status()["used"],15)
            self.online=False
            self.assertEqual(self.event(q,g,"c2","电脑离线当前请求",new=False),"sent")
            self.assertEqual(q.budget.status()["used"],16)
            self.assertFalse(any("PRIVATE_OLD_WEB_SYNTHETIC" in json.dumps(x,ensure_ascii=False) for x in self.wire.cloud))
            self.assertEqual([len(x["messages"]) for x in self.wire.cloud],[2,2])
            self.assertEqual(self.event(q,g,"c3","/cloud 超过上限",new=False),"generation_held")
            self.assertEqual(len(self.wire.cloud),2)
            self.assertEqual(q.budget.status()["used"],16)
            self.online=True;self.wire.unknown=True
            self.assertEqual(self.event(q,g,"u1","可能已送达",new=False),"text_uncertain")
            count=len(self.wire.messages())
        self.wire.unknown=False
        with self.host() as (s,q,g):
            self.assertEqual(self.event(q,g,"u1","可能已送达"),"empty")
            self.assertEqual(len(self.wire.messages()),count)
            self.assertEqual(q.budget.status()["used"],16)
            self.assertIn("uncertain",q.inbox.counts())

    def test_explicit_privacy_and_source_withdraw_between_media_upload_and_send(self):
        with self.host() as (s,q,g):
            b=self.web(s)
            b.post("live/private/mode",{"enabled":True})
            self.assertEqual(self.event(q,g,"private","这个QQ不应处理"),"disabled")
            self.assertFalse(self.wire.messages())
            b.post("live/private/mode",{"enabled":False})
            # Recheck source after fake upload response without trying a second
            # medium send or a second generation.
            def expire():
                user=self.get_ref(s,"v2","user")
                s.daily.store.withdraw(uid(),"turn",user.operation,mode="normal")
            # Fake HTTP handler runs in separate thread; don't call store
            # mutator inside body handler under source lock. Hook instead after
            # return at the trusted transport boundary.
            original=q.transport.upload
            def upload(*a,**k):
                result=original(*a,**k)
                expire();return result
            q.transport.upload=upload
            self.assertEqual(self.event(q,g,"v2","/voice 后续撤回",new=False),"media_withdrawn")
            self.assertEqual(len(self.wire.messages()),1)
            self.assertTrue(self.wire.uploads())
            self.assertEqual(q.inbox.counts(),{"done":1})

    def test_proactive_followup_and_old_outbox_not_duplicated(self):
        with self.host() as (s,q,g):
            due=datetime.now(timezone(timedelta(hours=8))).date().isoformat()
            text=f"QQ跟进｜兴趣｜合成试听｜{due}｜核对共鸣"
            self.assertEqual(self.event(q,g,"follow",text),"sent")
            self.assertEqual(q.dispatch_proactive(),"recent_activity")
            self.now+=q.policy.recent_activity_seconds+1
            self.assertEqual(q.dispatch_proactive(),"sent")
            self.assertNotIn("msg_id",self.wire.messages()[-1])
            count=len(self.wire.messages());self.assertEqual(q.dispatch_proactive(),"empty")
            self.assertEqual(len(self.wire.messages()),count)
            self.assertEqual(q.budget.status()["used"],0)

    def test_existing_receipt_and_unknown_pc_no_model_or_cloud_fallback(self):
        legacy=QQConversation(None,self.qq/"receipts",owner_id=self.owner)
        old=_event_op(self.owner,"old-receipt")
        self.assertEqual(legacy._reserve(old),"new");legacy._mark(old,"done")
        with self.host() as (s,q,g):
            self.assertEqual(self.event(q,g,"old-receipt","已处理过的合成问题"),"duplicate")
            self.assertFalse(self.wire.messages())
            self.online=None
            s.daily.run.backend.ready=lambda:False
            self.assertEqual(self.event(q,g,"unknown-pc","不应自动调用云",new=False),"not_replied")
            self.assertFalse(self.wire.cloud)
            self.assertEqual(q.budget.status()["used"],0)
            self.assertIn("没有调用云端",self.wire.messages()[-1]["content"])
