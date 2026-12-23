"""Real current-answer UI protocol + compute worker + shared #97 ledger + local synthetic TLS peer.

No ENV Key or live provider endpoint; a selected workspace hostname denotes the money target only.
"""
from datetime import date
from unittest.mock import patch
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
import json
from pathlib import Path
import ssl
from tempfile import TemporaryDirectory
from threading import Event,Thread
import time
import unittest
from uuid import uuid4
from amadeus import web_successor_current as mount,web_successor_text,web_successor_loopback as net
from amadeus import web_qwen38_text as codec,web_provider_service as gate
from amadeus.web_cloud_budget import RequestBudget
from research.clients.web_host_smoke import Client,make_certificate,waiting
from tests.test_web_transport import _serve
from tests.test_web_lan import _OPENSSL
from tests.test_web_qwen38_text import data,response


@unittest.skipUnless(_OPENSSL,"synthetic local TLS certificate")
class Product(unittest.TestCase):
    def setUp(self):
        from tests.successor_budget_fixture import make_ledger
        for clock in ("amadeus.web_cost_reservation._today","amadeus.web_successor_budget._today"):
            self.enterContext(patch(clock,return_value=date(2026,12,22)))
        self.root=Path(self.enterContext(TemporaryDirectory())).resolve();self.money=make_ledger(self.root)
        cert,self.key=make_certificate(_OPENSSL,self.root);self.pem=cert
        self.password="synthetic-only-login-98"
        self.received=[];self.wait=Event();self.release=Event();self.behavior="normal"
        case=self
        class Provider(BaseHTTPRequestHandler):
            def log_message(self,*args):pass
            def do_POST(self):
                body=self.rfile.read(int(self.headers["Content-Length"]))
                case.received.append((self.path,self.headers.get("Authorization"),json.loads(body)))
                case.wait.set();case.release.wait(4) if case.behavior=="stall" else None
                r=response()
                if case.behavior=="incomplete":r.pop("usage")
                if case.behavior=="truncated":r["choices"][0]["finish_reason"]="length"
                raw=data(r)
                try:
                    self.send_response(200);self.send_header("Content-Type","application/json")
                    self.send_header("Content-Length",str(len(raw)));self.end_headers();self.wfile.write(raw)
                except (OSError,ssl.SSLError):pass
        s=ThreadingHTTPServer(("127.0.0.1",0),Provider)
        tls=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER);tls.load_cert_chain(cert,self.key)
        s.socket=tls.wrap_socket(s.socket,server_side=True);thr=Thread(target=s.serve_forever,daemon=True);thr.start()
        self.addCleanup(s.server_close);self.addCleanup(thr.join,4);self.addCleanup(s.shutdown);self.addCleanup(self.release.set)
        self.transport=net.LoopbackTLS(s.server_port,cert.read_text(encoding="ascii"))
        self.text=web_successor_text.SuccessorText(ledger=self.money,transport=self.transport,workspace="ws-fixture",
              region=codec.REGION,model=codec.MODEL,timeout=3.)
        self.mock_dir=self.root/"local-preview";self.mock_dir.mkdir(mode=0o700)
        self.attempt=RequestBudget.create(self.mock_dir/"mock-voice98.sqlite3",daily=2,monthly=5)
        self.pair=gate._Pair(self.root/"cloud.db","cloud");self.addCleanup(self.pair.stop)
        self.srv=self.enterContext(mount.profile(self.pair,self.password,self.pem,self.key,text=self.text,mock_voice_count=self.attempt))
        self.enterContext(_serve(self.srv))
        self.c=Client(self.srv.server_port,ssl.create_default_context(cafile=str(cert)))
        self.assertEqual(self.c.call("/current76")[0],401);self.c.login(self.password,"Fixture 98")
        self.assertIn(b'current76-open',self.c.call("/")[1]);self.assertIn(mount.LABEL.encode(),self.c.call("/current76")[1])
        self.assertIn(codec.CONSENT.encode(),self.c.call("/current76.js")[1]);waiting(lambda:self.srv.compute.hub.catalog(),"no worker")

    def body(self):
        return dict(op_id=str(uuid4()),text="请看看纸。",confirm_current_text=True,successor_text_consent=codec.CONSENT)
    def turn(self,q=None):
        return self.c.api("current76/new",q or self.body())["turn"]
    def shown(self,t):
        def read():
            r=self.c.api("current76/show",{"turn":t})
            return r if r["status"] not in ("queued","running") else None
        return waiting(read,"missing outcome")

    def test_confirmed_product_flow_persists_only_current_bilingual_and_blocks_old_paths(self):
        from amadeus.web_successor_budget import SuccessorLedger
        self.c.api("chat",dict(op_id=str(uuid4()),text="NEVER_UPLOAD_HISTORY"))
        q=self.body();q.pop("successor_text_consent");self.c.api("current76/new",q,status=403)
        self.c.api("compute/start",dict(op_id=str(uuid4()),text="legacy",model=codec.MODEL),status=403)
        self.assertEqual(self.c.call("/provider73")[0],403);self.assertEqual(self.received,[])
        q=self.body();t=self.turn(q);view=self.shown(t)
        self.assertEqual(view["status"],"done");self.assertEqual(view["mode"],"mock")
        self.assertIn("紙",view["parts"][0]["ja"])
        self.assertEqual(len(self.received),1);path,authorization,body=self.received[0]
        self.assertIsNone(authorization);self.assertEqual(path,codec.PATH)
        self.assertEqual(body["model"],codec.MODEL);self.assertEqual(body["messages"][-1]["content"],q["text"])
        self.assertNotIn("NEVER_UPLOAD_HISTORY",json.dumps(body))
        self.c.api("current76/new",q,status=409);self.assertEqual(len(self.received),1)
        reopened=SuccessorLedger(self.money.path);self.assertFalse(reopened.status()["unresolved"])
    def test_receipted_bad_answer_kept_on_hold_and_does_not_deliver(self):
        self.behavior="truncated";t=self.turn();self.assertNotEqual(self.shown(t)["status"],"done")
        self.assertEqual(len(self.received),1)
        from amadeus.web_successor_budget import SuccessorLedger
        self.money=SuccessorLedger(self.money.path)
        req=codec.prepare(workspace="ws-fixture",model=codec.MODEL,region=codec.REGION,current_text="再问一次",consent=codec.CONSENT)
        with self.assertRaises(ValueError):self.money.admit(req.target,req.body)
        self.assertFalse(any("紙を見ます" in m["text"] for m in self.pair.state()["messages"]))
    def test_missing_usage_stops_shared_speech_and_survives_reopen(self):
        self.behavior="incomplete";t=self.turn();self.assertNotEqual(self.shown(t)["status"],"done")
        from amadeus.web_successor_budget import SuccessorLedger
        from amadeus.web_successor_voice import FixtureVoice,PROFILE
        money=SuccessorLedger(self.money.path);self.assertTrue(money.status()["unresolved"])
        voice=FixtureVoice(profile=PROFILE,ledger=money,transport=self.transport)
        with self.assertRaises(ValueError):voice.synthesize("おはよう。",Event())
        self.assertEqual(len(self.received),1)
    def test_cancel_in_flight_suppresses_old_answer_and_duplicate_send(self):
        self.behavior="stall";t=self.turn();self.assertTrue(self.wait.wait(4))
        # The hub cancellation is polled asynchronously by its worker. First prove
        # the worker observed it, then release the deliberately late synthetic response.
        run=self.srv.compute.workers[0]._run
        self.assertIsNotNone(run)
        self.c.api("current76/stop",{"turn":t});self.c.api("current76/show",{"turn":t},status=404)
        waiting(lambda:run.cancel.is_set(),"worker did not observe cancellation")
        waiting(lambda:self.money.status()["unresolved"],"unconfirmed ticket")
        self.release.set()
        req=codec.prepare(workspace="ws-fixture",model=codec.MODEL,region=codec.REGION,current_text="取消",consent=codec.CONSENT)
        with self.assertRaises(ValueError):self.money.admit(req.target,req.body)
        self.assertEqual(len(self.received),1)
