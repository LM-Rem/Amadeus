"""Actual legacy ledger formats, formal dual profile, fake Tencent and Ollama only."""
from copy import deepcopy
from datetime import datetime,timezone
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import RLock,Thread,Event
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from hashlib import sha256
import json,os,subprocess,sys,shutil
from uuid import uuid4

from amadeus import web_component_formal_qq as q
from amadeus import web_component_formal_activation as a
from amadeus import web_component_cold_capture as cold
from amadeus import web_compute
from amadeus.web_component_evidence_reply import ComponentEvidenceReply
from amadeus.web_amf2_runtime import LoopbackModel
from amadeus.qq_core import QQConversation,_event_op
from amadeus.qq_channel import QQInbox
from amadeus.qq_transport import QQInbound
from tests import test_web_component_formal_dual280 as bootfx
from tests import test_web_component_cold_capture281 as capfx
from tests.test_web_component_persistent_qq249 import FakeHTTP,GatewayFixture
from tools import component_owner_identity280 as ids

uid=lambda:str(uuid4())
MODEL="fixture-qq285"
OWNER="fixture-owner"
APP="synthetic-qq285"


class QQ285(TestCase):
    setUpClass=classmethod(bootfx.FormalDual280.setUpClass.__func__)
    setUp=bootfx.FormalDual280.setUp
    sign=bootfx.FormalDual280.sign
    fence=bootfx.FormalDual280.fence
    boot=bootfx.FormalDual280.boot
    serve_peer=bootfx.FormalDual280.serve

    def fixture(self):
        self.pc=self.boot("pc");self.cl=self.boot("cloud")
        self.pc.reconcile(self.serve_peer("cloud").server_port,self.lanes["cloud"][1])
        # Use the actual #281 capture fixture; add its completed durable old
        # receipt and a terminal unknown delivery before collecting cold data.
        c=capfx.Capture281();c.setUp();self.addCleanup(c.doCleanups)
        inbox=QQInbox(c.q/cold.QQ["inbox"],OWNER)
        receipt=QQConversation(None,c.q/cold.QQ["dialogue"],owner_id=OWNER)
        now=datetime.now(timezone.utc).isoformat()
        self.done_id="fixture-old-completed";op=_event_op(OWNER,self.done_id)
        self.assertEqual(inbox.put(QQInbound(self.done_id,OWNER,"old synthetic text",now)),"accepted")
        r=inbox.claim();receipt._reserve(op);receipt._mark(op,"done");inbox.finish(r[0],receipt="old-platform-ack")
        self.expired_id="fixture-old-expired"
        inbox.put(QQInbound(self.expired_id,OWNER,"old held text",now));inbox.cancel_pending()
        c.full()
        self.c=c;self.review=cold.verify_pair(c.dst["cloud"],c.dst["pc"],expected_approval=c.a)
        self.review282={"capture":self.review["pair_capture_sha256"],"pair":self.pair,"file_hashes":self.review["files_sha256"]}
        self.active=self.t/"qq-active";self.anchor_dir=self.t/"qq-floor"
        e,g,b=self.profile.validate()
        p={"format":q.FORMAT,"scope":q.SCOPE,"profile":b,"pair":self.pair,"epoch":self.epoch,"approval":uid(),
           "from_ms":g["from_ms"],"until_ms":g["until_ms"],"cold_approval":c.a,"capture_sha256":self.review["pair_capture_sha256"],
           "files_sha256":{k:self.review["files_sha256"]["qq/"+k] for k in cold.QQ},
           "cloud_shadow":str(c.dst["cloud"]),"pc_shadow":str(c.dst["pc"]),"active":str(self.active),"checkpoint":str(self.anchor_dir),
           "owner":OWNER,"app_id":APP,"route":"loopback","model":MODEL}
        self.payload=p;self.approved=True
        def sign(data):
            with TemporaryDirectory() as td:
                d=Path(td);m=d/"msg";m.write_bytes(data)
                return ids._run(self.crypto,("pkeyutl","-sign","-inkey",self.base/"owner"/"private.pk8","-passin","stdin","-rawin","-in",m),folder=d,secret=self.secret).hex()
        self.sign_qq=sign
        self.grant=q.sign_enrolled_owner(self.profile,p,self.base/"owner",lambda:self.secret,confirmed_digest=a.digest(p))
        self.calls=[];self.wire=FakeHTTP(OWNER);self.addCleanup(self.wire.stop);self.gateway=GatewayFixture(OWNER)
        calls=self.calls;fixture=self
        class Model(BaseHTTPRequestHandler):
            def log_message(self,*_):pass
            def answer(self,obj):
                raw=json.dumps(obj,ensure_ascii=False).encode()
                self.send_response(200);self.send_header("Content-Length",str(len(raw)));self.end_headers();self.wfile.write(raw)
            def do_GET(self):
                if self.path not in ("/api/tags","/api/ps"):raise AssertionError(self.path)
                self.answer({"models":[{"name":MODEL,"digest":"f"*64,"size":2000000,"details":{"format":"gguf"}}]})
            def do_POST(self):
                body=json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                if self.path=="/api/show":
                    self.answer({"capabilities":["completion"],"model_info":{"general.architecture":"fixture"}})
                elif self.path=="/api/chat":
                    calls.append(body);obj={"ja":"合成テストです。","zh":"合成测试答复。","face":"neutral","motion":None}
                    if getattr(fixture,'synthetic_qq_action',None) is not None:obj['qq']=fixture.synthetic_qq_action
                    self.answer({"done":True,"model":MODEL,"message":{"role":"assistant","content":json.dumps(obj,ensure_ascii=False)}})
                else:raise AssertionError(self.path)
        http=ThreadingHTTPServer(("127.0.0.1",0),Model)
        worker=Thread(target=http.serve_forever,kwargs={"poll_interval":.02},daemon=True);worker.start()
        self.addCleanup(lambda:(http.shutdown(),http.server_close(),worker.join(2)))
        self.enterContext(patch.object(web_compute,"_OLLAMA_PORT",http.server_port))
        self.server=SimpleNamespace(gate=RLock(),sessions={},daily=SimpleNamespace(store=self.stores["cloud"],
            run=ComponentEvidenceReply(self.stores["cloud"],LoopbackModel(MODEL),enabled=True),sessions={}))

    @contextmanager
    def mount(self,grant=None):
        with q.mount(self.server,self.cl,self.profile,self.grant if grant is None else grant,cold_review=self.review282,
                secret_source=lambda:"synthetic-secret",request=self.wire.request,connect=self.gateway.connect,
                still_granted=lambda:self.approved) as lane:
            yield lane

    def event(self,lane,mid,content):
        stop=self.gateway.prepare(mid,content,new=True)
        lane.gateway=__import__("amadeus.qq_transport",fromlist=["QQGateway"]).QQGateway(lane.transport,connect=lane._connect)
        lane.gateway.run(lane.on_message,stop,max_reconnects=0)
        return lane.process_once()

    def test_signed_takeover_actual_protocol_and_no_replay(self):
        self.fixture()
        with self.assertRaises(ValueError):
            with self.mount():pass
        self.assertEqual(self.wire.calls,[])
        with self.assertRaisesRegex(ValueError,"live_peer_checkpoint"):
            with q.mount(self.server,self.cl,self.profile,self.grant,cold_review=self.review282,secret_source=lambda:None,
                         request=self.wire.request,connect=self.gateway.connect,still_granted=lambda:True,live=True):pass
        q.provision(self.profile,self.grant,self.cl,cold_review=self.review282)
        self.assertEqual(q._hashes(self.active),self.payload["files_sha256"])
        with self.assertRaises(ValueError):q.provision(self.profile,self.grant,self.cl,cold_review=self.review282)
        with self.mount() as lane:
            self.assertEqual(lane.on_message(QQInbound("new-disabled",OWNER,"disabled",datetime.now(timezone.utc).isoformat())),"disabled")
            self.assertEqual(self.wire.calls,[])
            with self.assertRaises(ValueError):
                with self.mount():pass
            _,binding=q.validated(self.profile,self.grant)
            child=subprocess.run([sys.executable,"-B","-X","utf8","-c",
                "from pathlib import Path; from amadeus.web_component_formal_qq import _Ledger; import sys; l=_Ledger(Path(sys.argv[1]),Path(sys.argv[2]),sys.argv[3]); l.__enter__()",
                str(self.active),str(self.anchor_dir),binding],capture_output=True,text=True,timeout=15)
            self.assertNotEqual(child.returncode,0);self.assertIn("component_host_in_use",child.stderr)
            initial=lane.checkpoint_observation()
            lane.enable()
            self.assertEqual(self.event(lane,self.done_id,"old fixture text"),"empty")
            self.assertEqual(self.event(lane,self.expired_id,"expired fixture text"),"empty")
            self.assertFalse(self.wire.messages())
            self.assertEqual(self.event(lane,"fixture-new","new synthetic question"),"sent")
            self.assertEqual(len(self.calls),1);self.assertEqual(len(self.wire.messages()),1)
            self.assertEqual(self.wire.messages()[0]["msg_id"],"fixture-new")
            self.assertEqual(lane.budget.status()["used"],1)
            self.assertEqual(self.cl.store.stats(mode="normal")["head"],2)
            retained=lane.checkpoint_observation()
            self.assertTrue(q.checkpoint_later(initial,retained))
            with self.assertRaisesRegex(ValueError,"checkpoint_rollback"):q.checkpoint_later(retained,initial)
            wrong=deepcopy(retained);wrong["digest"]="a"*64
            with self.assertRaisesRegex(ValueError,"checkpoint_rollback"):q.checkpoint_later(retained,wrong)
        with self.mount() as lane:
            lane.enable()
            self.assertEqual(self.event(lane,"fixture-new","redelivered"),"empty")
            self.assertEqual(len(self.calls),1);self.assertEqual(len(self.wire.messages()),1)
            self.assertEqual(self.event(lane,"explicit-cloud","/cloud request"),"not_replied")
            self.assertEqual(len(self.calls),1);self.assertEqual(lane.budget.status()["used"],1)
            self.approved=False
            self.assertEqual(lane.on_message(QQInbound("revoked",OWNER,"revoked",datetime.now(timezone.utc).isoformat())),"disabled")
        self.assertEqual(q._hashes(self.c.dst["cloud"]/"qq"),self.payload["files_sha256"])
        self.assertEqual(q._hashes(self.active)["daily_cloud"],self.payload["files_sha256"]["daily_cloud"])
        # Reinstalling an old inbox copy must be refused before gateway.
        shutil.copyfile(self.c.dst["cloud"]/"qq"/cold.QQ["inbox"],self.active/cold.QQ["inbox"])
        self.approved=True
        with self.assertRaisesRegex(ValueError,"dirty_or_rollback"):
            with self.mount():pass

    def test_grant_and_dirty_recovery_fail_closed(self):
        self.fixture()
        bad=deepcopy(self.grant);bad["payload"]["app_id"]="different-app"
        with self.assertRaises(ValueError):q.provision(self.profile,bad,self.cl,cold_review=self.review282)
        wrong=deepcopy(self.payload);wrong["owner"]="wrong-owner"
        signed=q.sign_review(self.profile,wrong,self.sign_qq,confirmed_digest=a.digest(wrong))
        with self.assertRaisesRegex(ValueError,"old_owner_mismatch"):q.provision(self.profile,signed,self.cl,cold_review=self.review282)
        self.assertFalse(self.active.exists())
        q.provision(self.profile,self.grant,self.cl,cold_review=self.review282)
        _,binding=q.validated(self.profile,self.grant)
        with q._Ledger(self.active,self.anchor_dir,binding) as ledger:
            with self.assertRaises(RuntimeError):
                with ledger.operation():raise RuntimeError("simulated interruption after uncertain effect")
        with self.assertRaisesRegex(ValueError,"dirty_or_rollback"):
            with self.mount():pass
        self.assertEqual(self.wire.calls,[])
