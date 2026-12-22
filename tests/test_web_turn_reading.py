"""Current-turn-only continuous speech with honest count/cost gates. Local TLS & synthetic providers only."""
from datetime import date
from http.client import HTTPSConnection
import json
import os
from pathlib import Path
import ssl
import sys
from tempfile import TemporaryDirectory
from threading import Event
from concurrent.futures import ThreadPoolExecutor
from unittest import TestCase,skipUnless
from unittest.mock import patch

from amadeus import web_current_speech as cur,web_turn_reading as whole,web_voice
from amadeus.web_cloud_budget import RequestBudget
from research.clients.web_host_smoke import Client,make_certificate,waiting
from research.clients.web_metered_speech89_fixture import make,wire
from tests import test_web_current_speech as old
from tests.test_web_dashscope_tts import sdk_sentence_stream
from tests.test_web_lan import _OPENSSL
from tests.test_web_transport import _serve
from tests import test_daily_provider85 as host


def step(client,t,cursor,index):
    conn=HTTPSConnection("127.0.0.1",client.port,context=client.trusted,timeout=4)
    try:
        conn.request("POST","/api/turn95/next",json.dumps({"turn":t,"cursor":cursor,"index":index}),{
            "Content-Type":"application/json","Cookie":client.cookie,"X-CSRF-Token":client.csrf,"Origin":client.origin})
        r=conn.getresponse();b=r.read();return r.status,b,r.getheader("X-Amadeus-Turn-Step")
    finally:conn.close()


@skipUnless(_OPENSSL,"local TLS")
class Turns(TestCase):
    question=old.ConfirmedVoice.question

    def setUp(self):
        self.root=Path(self.enterContext(TemporaryDirectory()))
        self.cert,self.key=make_certificate(_OPENSSL,self.root)
        self.password="synthetic-turn-test-password"
        self.trust=ssl.create_default_context(cafile=str(self.cert))
        self.budget=RequestBudget.create(self.root/"budget.db",daily=6,monthly=7)
        self.enterContext(patch("amadeus.web_cost_reservation._today",return_value=date(2026,12,22)))

    def start(self,backend=None,paid=None):
        s=self.enterContext(cur.fixture(self.root/"state.db",self.password,self.cert,self.key,self.budget.path,
                                       speech_backend=backend))
        self.enterContext(whole.mount(s,paid_check=paid));self.enterContext(_serve(s));self.s=s
        self.c=Client(s.server_port,self.trust);self.b=Client(s.server_port,self.trust)
        self.assertEqual(self.c.call("/turn95.js")[0],401)
        self.c.login(self.password,"mock-one");self.b.login(self.password,"mock-two")
        waiting(lambda:s.compute.hub.catalog(),"offline")
        return s

    def quote(self,t):return self.c.api("turn95/quote",{"turn":t})
    def approve(self,t,p):return self.c.api("turn95/approve",{"turn":t,"offer":p["offer"],
                                                   "consent":whole.CONSENTS[p["mode"]]})["cursor"]

    def test_current_snapshot_single_use_and_strictly_sequential_receipts(self):
        self.start();_,t,review=self.question();p=self.quote(t)
        self.assertIn(b"quote95",self.c.call("/current76")[1])
        self.assertIn(b"amadeus-turn95-ready",self.c.call("/current76.js")[1])
        self.assertEqual(p["rows"],[{"ja":a["ja"],"zh":a["zh"]} for a in review["parts"]])
        self.assertEqual((p["total"],p["mode"],self.budget.usage()["day_tts"]),(3,"mock",0))
        self.c.api("turn95/approve",{"turn":t,"offer":p["offer"],"consent":cur.CONSENT},status=403)
        self.b.api("turn95/approve",{"turn":t,"offer":p["offer"],"consent":whole.CONSENTS["mock"]},status=404)
        stamp=self.approve(t,p)
        self.c.api("turn95/approve",{"turn":t,"offer":p["offer"],"consent":whole.CONSENTS["mock"]},status=403)
        self.assertEqual(self.budget.usage()["day_tts"],0)
        self.c.api("current76/speak",{"turn":t,"index":1,"consent":cur.CONSENT},status=409)
        for i in range(3):
            self.assertEqual(step(self.c,t,stamp,i+1)[0],409)
            status,b,next_stamp=step(self.c,t,stamp,i)
            self.assertTrue(status==200 and b.startswith(b"RIFF") and next_stamp)
            self.assertEqual(step(self.c,t,stamp,i)[0],409)
            stamp=next_stamp
        self.assertEqual(self.budget.usage()["day_tts"],3)
        self.c.api("turn95/quote",{"turn":t},status=409)

    def test_revoke_and_new_message_discard_late_wav(self):
        self.start();_,t,_=self.question();stamp=self.approve(t,self.quote(t))
        started,release=Event(),Event()
        def slow(ja,cancel):
            started.set();release.wait(4)
            return web_voice.MockVoiceBackend(delay=0).synthesize(ja,Event())
        with patch.object(self.s.current76.speech,"synthesize",side_effect=slow),ThreadPoolExecutor(max_workers=1) as pool:
            job=pool.submit(step,self.c,t,stamp,0)
            try:
                self.assertTrue(started.wait(2));self.assertEqual(step(self.c,t,stamp,0)[0],409)
                self.b.api("revoke",{"id":self.c.device})
            finally:release.set()
            self.assertEqual(job.result()[0],401)
        self.assertEqual(self.budget.usage()["day_tts"],1)

    def test_old_offer_or_previous_turn_cannot_spend_and_cost_shortage_does_not_part_send(self):
        self.start();_,t,_=self.question();p=self.quote(t);p2=self.quote(t)
        self.c.api("turn95/approve",{"turn":t,"offer":p["offer"],"consent":whole.CONSENTS["mock"]},status=403)
        with self.s.gate: self.s.current76.by_owner[self.c.device].grant95.quote_until=0
        self.c.api("turn95/approve",{"turn":t,"offer":p2["offer"],"consent":whole.CONSENTS["mock"]},status=403)
        self.c.api("current76/stop",{"turn":t});self.c.api("turn95/quote",{"turn":t},status=404)
        _,t,_=self.question()
        for i in range(4):self.budget.reserve("text")
        self.c.api("turn95/quote",{"turn":t},status=409)
        self.assertEqual(self.budget.usage()["day_tts"],0)

    def test_soft_confirmed_rows_only_settle_before_next_and_default_is_off(self):
        ledger,backend=make(self.root)
        calls=self.enterContext(wire(ledger))
        self.enterContext(patch("amadeus.web_compute.MockComputeBackend.generate",return_value=
                                "紙です。舟です。｜这是纸。这是船。"))
        s=self.start(backend);_,t,_=self.question()
        self.assertEqual(self.c.api("turn95/quote",{"turn":t},status=403)["error"],"provider_turn_disabled")
        s.turn95_check=lambda:True  # trusted operator change simulated only in isolated fixture
        p=self.quote(t);self.assertEqual(p["mode"],"beijing-soft");stamp=self.approve(t,p)
        self.assertEqual(len(calls),0)
        for i in range(2):
            code,b,stamp=step(self.c,t,stamp,i);self.assertEqual(code,200);self.assertTrue(b.startswith(b"RIFF"))
            self.assertEqual((len(calls),ledger.status()["unresolved"],ledger.status()["meteredTtsChars"]),(i+1,0,2*(i+1)))
            self.assertEqual(json.loads(calls[-1][0])["input"]["text"],p["rows"][i]["ja"])

    def test_unmetered_first_audio_never_exposes_next_receipt(self):
        ledger,backend=make(self.root)
        calls=self.enterContext(wire(ledger,raw=sdk_sentence_stream().replace(b'"characters": 2',b'"unknown": 2')))
        self.enterContext(patch("amadeus.web_compute.MockComputeBackend.generate",return_value=
                                "紙です。舟です。｜这是纸。这是船。"))
        self.start(backend,lambda:True);_,t,_=self.question();stamp=self.approve(t,self.quote(t))
        code,b,receipt=step(self.c,t,stamp,0)
        self.assertEqual((code,receipt,len(calls),ledger.status()["unresolved"]),(409,None,1,1))
        self.assertFalse(b.startswith(b"RIFF"));self.assertEqual(step(self.c,t,stamp,1)[0],409)
        self.assertEqual(len(calls),1)


    def test_expired_paid_scope_invalidates_grant_not_revived_by_reopening(self):
        ledger,backend=make(self.root);allow=[True]
        calls=self.enterContext(wire(ledger))
        self.enterContext(patch("amadeus.web_compute.MockComputeBackend.generate",return_value=
                                "紙です。舟です。｜这是纸。这是船。"))
        self.start(backend,lambda:allow[0]);_,t,_=self.question();stamp=self.approve(t,self.quote(t))
        allow[0]=False
        self.assertEqual(step(self.c,t,stamp,0)[0],403)
        allow[0]=True
        self.assertEqual(step(self.c,t,stamp,0)[0],409)
        self.assertEqual((len(calls),ledger.status()["ttsAttempts"],self.budget.usage()["day_tts"]),(0,0,0))


@skipUnless(sys.platform.startswith("linux") and os.geteuid()!=0 and _OPENSSL,"#85 Linux AMF1 service")
class SameDailyStore(TestCase):
    setUp=host.Local.setUp
    cred=host.Local.cred
    def test_mount_real_daily_service_and_keep_two_request_budget(self):
        from amadeus import web_daily_provider85 as daily
        srv=self.enterContext(daily.open_service(self.s,self.c,port=0,local_avatar=True))
        self.enterContext(whole.mount(srv));self.enterContext(_serve(srv))
        client=Client(srv.server_port,self.trust);client.login(self.password,"synthetic-95")
        self.assertIn(b"start95",client.call("/current76")[1]);waiting(lambda:srv.compute.hub.catalog(),"offline")
        t,_=host.Local.turn(self,client)
        self.assertEqual(client.api("turn95/quote",{"turn":t},status=409)["error"],"turn_budget_insufficient")
        with patch("amadeus.web_compute.MockComputeBackend.generate",return_value="紙です。舟です。｜这是纸。这是船。"):
            t,_=host.Local.turn(self,client)
        p=client.api("turn95/quote",{"turn":t})
        stamp=client.api("turn95/approve",{"turn":t,"offer":p["offer"],"consent":whole.CONSENTS["mock"]})["cursor"]
        for i in range(2):
            status,_,stamp=step(client,t,stamp,i);self.assertEqual(status,200)
        self.assertEqual(srv.current76.budget.usage()["remaining"],0)
