"""Same private TLS endpoint, actual #98 current turn + #86 + #101; no remote account or API Key."""
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
import json
from pathlib import Path
import ssl
from tempfile import TemporaryDirectory
from threading import Event, Thread
from unittest import TestCase,skipUnless
from unittest.mock import patch
from uuid import uuid4

from amadeus import web_daily_avatar as avatar,web_current_speech as old,web_provider_service as gate
from amadeus import web_qwen38_text as txt,web_qwen_audio31 as aud,web_successor_current as ui,web_successor_read99 as read
from amadeus.web_cloud_budget import RequestBudget
from amadeus.web_successor_text import SuccessorText
from amadeus.web_successor_loopback import LoopbackTLS
from amadeus.web_successor_voice import FixtureVoice,PROFILE
from research.clients.web_host_smoke import Client,make_certificate,waiting
from tests.successor_budget_fixture import make_ledger
from tests.test_web_qwen_audio31 import encode,sentence,final
from tests.test_web_lan import _OPENSSL
from tests.test_web_transport import _serve
from tests.test_web_turn_reading import step


@skipUnless(_OPENSSL,"private TLS fixture")
class Both(TestCase):
    def setUp(self):
        for clk in ("amadeus.web_successor_budget._today","amadeus.web_cost_reservation._today"):
            self.enterContext(patch(clk,return_value=date(2026,12,22)))
        self.root=Path(self.enterContext(TemporaryDirectory())).resolve()
        m=self.root/"fixture";m.mkdir(mode=0o700)
        cert,key=make_certificate(_OPENSSL,self.root)
        self.money=make_ledger(m,yuan=5)
        case=self;self.calls=[];self.fail_voice=False;self.stall=False;self.started,self.release=Event(),Event()
        class Peer(BaseHTTPRequestHandler):
            def log_message(self,*a):pass
            def do_POST(inner):
                obj=json.loads(inner.rfile.read(int(inner.headers["Content-Length"])))
                case.calls.append((inner.path,obj,inner.headers.get("Authorization"),case.money.status()["unresolved"]))
                if inner.path==txt.PATH:
                    d={"model":txt.MODEL,"choices":[{"finish_reason":"stop","message":{"role":"assistant","content":
                        json.dumps({"ja":"確認しました。紙を見ます。テストです。","zh":"确认了。看看纸。是测试。"})}}],
                        "usage":{"prompt_tokens":54,"completion_tokens":24,"total_tokens":78}}
                    mime="application/json";raw=json.dumps(d).encode()
                else:
                    case.started.set()
                    if case.stall:case.release.wait(4)
                    mime="text/event-stream";raw=encode(sentence()+[final()])
                    if case.fail_voice:raw=raw[:-75]
                try:
                    inner.send_response(200);inner.send_header("Content-Type",mime)
                    inner.send_header("Content-Length",str(len(raw)));inner.end_headers();inner.wfile.write(raw)
                except (OSError,ssl.SSLError):pass
        peer=ThreadingHTTPServer(("127.0.0.1",0),Peer)
        ctx=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER);ctx.load_cert_chain(cert,key)
        peer.socket=ctx.wrap_socket(peer.socket,server_side=True);thr=Thread(target=peer.serve_forever,daemon=True);thr.start()
        self.addCleanup(peer.server_close);self.addCleanup(thr.join,3);self.addCleanup(peer.shutdown);self.addCleanup(self.release.set)
        transport=LoopbackTLS(peer.server_port,cert.read_text("ascii"))
        self.a=FixtureVoice(profile=PROFILE,ledger=self.money,transport=transport)
        text=SuccessorText(ledger=self.money,transport=transport,workspace="ws-fixture",region=txt.REGION,model=txt.MODEL)
        pair=gate._Pair(self.root/"app.db","cloud");self.addCleanup(pair.stop)
        self.mock=RequestBudget.create(self.root/"mock-voice98.sqlite3",daily=2,monthly=5)
        pw="synthetic-only-next-voice"
        self.s=self.enterContext(ui.profile(pair,pw,cert,key,text=text,mock_voice_count=self.mock))
        self.enterContext(avatar.mount(self.s))
        wrong=FixtureVoice(profile=PROFILE,ledger=self.money,transport=LoopbackTLS(peer.server_port,cert.read_text("ascii")))
        with self.assertRaisesRegex(ValueError,"shared_successor_fixture_required"):
            with read.mount(self.s,voice=wrong,ledger=self.money):pass
        self.enterContext(read.mount(self.s,voice=self.a,ledger=self.money));self.enterContext(_serve(self.s))
        self.c=Client(self.s.server_port,ssl.create_default_context(cafile=str(cert)))
        self.b=Client(self.s.server_port,self.c.trusted)
        self.c.login(pw,"mock-device-A");self.b.login(pw,"mock-device-B")
        waiting(lambda:self.s.compute.hub.catalog(),"fixture worker missing")

    def turn(self):
        op={"op_id":str(uuid4()),"text":"纸船问候","confirm_current_text":True,"successor_text_consent":txt.CONSENT}
        t=self.c.api("current76/new",op)["turn"]
        def ready():
            r=self.c.api("current76/show",{"turn":t});return r if r["status"]=="done" else None
        return t,waiting(ready,"fixture reply missing")

    def one(self,t,d,i=1):
        return {"turn":t,"index":i,"estimateNano":d["parts"][i]["estimateNano"],"consent":read.ONE,"planYuan":d["planYuan"]}

    def test_single_then_new_ordered_current_turn_on_actual_shared_token_ledger(self):
        self.assertIn(b"speech101",self.c.call("/current76")[1]);self.assertIn(b"start95",self.c.call("/current76")[1])
        self.assertIn(read.ONE.encode(),self.c.call("/current76.js")[1]);self.assertIn(read.ALL.encode(),self.c.call("/turn95.js")[1])
        self.assertNotIn(b"qwen3-tts-flash",self.c.call("/current76.js")[1]);t,d=self.turn()
        self.assertEqual((d["mode"],len(d["parts"]),d["planYuan"]),(read.MODE,3,5))
        self.assertEqual([r["estimateNano"] for r in d["parts"]],[7584000]*3)
        req=self.one(t,d)
        for override in ({"consent":old.PAID_CONSENT},{"estimateNano":1},{"planYuan":10},{"text":"browser text"}):
            self.c.api("current76/speak",{**req,**override},status=403)
        self.b.api("current76/speak",req,status=404)
        self.c.api("voice/start",{},status=403)
        self.assertEqual(len(self.calls),1)
        self.assertTrue(self.c.api("current76/speak",req).startswith(b"RIFF"))
        self.c.api("current76/speak",req,status=409);self.c.api("turn95/quote",{"turn":t},status=409)
        t,d=self.turn();p=self.c.api("turn95/quote",{"turn":t})
        self.assertEqual((p["mode"],p["estimate"],p["total"]),(read.MODE,22752000,3))
        self.c.api("turn95/approve",{"turn":t,"offer":p["offer"],"consent":read.ONE},status=403)
        cursor=self.c.api("turn95/approve",{"turn":t,"offer":p["offer"],"consent":read.ALL})["cursor"]
        for i in range(3):
            old_cursor=cursor;status,b,cursor=step(self.c,t,cursor,i);self.assertEqual(status,200)
            self.assertTrue(b.startswith(b"RIFF"));self.assertEqual(step(self.c,t,old_cursor,i)[0],409)
        st=self.money.status()
        self.assertEqual((st["textAttempts"],st["ttsAttempts"],st["unresolved"],self.mock.usage()["day_tts"]),(2,4,0,0))
        only_voice=[body["input"]["text"] for path,body,key,u in self.calls if path==aud.PATH]
        self.assertEqual(only_voice,[d["parts"][1]["ja"]]+[r["ja"] for r in d["parts"]])
        self.assertTrue(all(k is None and u==1 for _,_,k,u in self.calls))
        self.assertGreater(st["meteredTtsOutputTokens"],0)

    def test_partial_receipt_stops_shared_text_and_never_fetches_next(self):
        t,d=self.turn();p=self.c.api("turn95/quote",{"turn":t})
        cursor=self.c.api("turn95/approve",{"turn":t,"offer":p["offer"],"consent":read.ALL})["cursor"]
        self.fail_voice=True
        code,body,receipt=step(self.c,t,cursor,0)
        self.assertEqual((code,receipt),(409,None));self.assertFalse(body.startswith(b"RIFF"))
        self.assertEqual(step(self.c,t,cursor,1)[0],409)
        nxt=self.c.api("current76/new",{"op_id":str(uuid4()),"text":"防重发","confirm_current_text":True,
                                        "successor_text_consent":txt.CONSENT})["turn"]
        def failed():
            a=self.c.api("current76/show",{"turn":nxt});return a["status"] not in ("queued","running")
        waiting(failed,"expected blocked successor text")
        self.assertEqual((len(self.calls),self.money.status()["unresolved"],self.mock.usage()["day_tts"]),(2,1,0))

    def test_inflight_revoke_never_returns_wav(self):
        t,d=self.turn();self.stall=True
        with ThreadPoolExecutor(max_workers=1) as pool:
            job=pool.submit(self.c.call,"/api/current76/speak",self.one(t,d))
            try:
                self.assertTrue(self.started.wait(2));self.b.api("revoke",{"id":self.c.device})
                status,body,_=job.result(timeout=3);self.assertNotEqual(status,200);self.assertTrue(isinstance(body,dict))
            finally:self.release.set()
        self.assertEqual((len(self.calls),self.money.status()["unresolved"]),(2,1))

    def test_stop_is_idempotent_after_current_stop_and_scoped_to_owner(self):
        t1,_=self.turn()
        self.assertEqual(self.c.api("current76/stop",{"turn":t1}),{"stopped":True})
        self.assertEqual(self.c.api("turn95/stop",{"turn":t1}),{"stopped":True})
        t2,d2=self.turn()
        self.assertEqual(self.c.api("turn95/stop",{"turn":t1}),{"stopped":True})
        self.assertEqual(self.c.api("current76/show",{"turn":t2})["status"],d2["status"])
        self.assertEqual(self.b.api("turn95/stop",{"turn":t2}),{"stopped":True})
        self.assertEqual(self.c.api("current76/show",{"turn":t2})["status"],d2["status"])
        self.assertEqual(self.c.api("turn95/stop",{"turn":t2}),{"stopped":True})
        self.c.api("turn95/quote",{"turn":t2},status=404)
