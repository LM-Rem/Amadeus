"""Offline #89: metering never invokes an additional provider endpoint or accepts estimated usage."""
import json
import http.client
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
import ssl
from threading import Thread
from types import SimpleNamespace
from datetime import date
from concurrent.futures import ThreadPoolExecutor
from tempfile import TemporaryDirectory
from pathlib import Path
from threading import Event
from unittest import TestCase,skipUnless
from unittest.mock import patch

from amadeus import web_metered_speech as metered, web_current_speech as current, web_soft_budget as soft
from research.clients.web_metered_speech89_fixture import ORIGIN,WORKSPACE,make,wire
from tests import test_web_current_speech as previous
from tests.test_web_dashscope_tts import sdk_sentence_stream
from tests.test_web_lan import _OPENSSL


class TerminalUsage(TestCase):
    def test_only_final_same_response_usage_and_no_duplicate_fields(self):
        def frame(obj):return b"data:"+json.dumps(obj).encode()+b"\n\n"
        def stop(usage):return frame({"output":{"finish_reason":"stop"},"usage":usage})
        ok=stop({"characters":3,"input_tokens":0,"output_tokens":0})
        self.assertEqual(metered.final_usage(frame({"usage":{"characters":0}})+ok,20),{"characters":3})
        self.assertEqual(metered.final_usage(frame({"usage":{"characters":3}})+ok,20),{"characters":3})
        self.assertEqual(metered.final_usage(ok.rstrip(),20),{"characters":3})
        for raw in (stop(None),stop({}),stop({"characters":True}),stop({"characters":21}),
                    stop({"characters":0}),stop({"characters":2,"input_tokens":3}),
                    stop({"characters":2,"irrelevant":"discarding this would hide metering changes"}),
                    frame({"usage":{"characters":2}})+ok,ok+ok,ok[:-10],
                    ok.replace(b'"characters": 3',b'"characters": 9, "characters": 3'),
                    frame({"usage":{"characters":3}})):
            with self.subTest(raw=raw[:44]),self.assertRaises(ValueError):metered.final_usage(raw,20)


@skipUnless(_OPENSSL,"local test TLS required")
class DailySoftVoice(TestCase):
    setUp=previous.ConfirmedVoice.setUp
    start=previous.ConfirmedVoice.start
    question=previous.ConfirmedVoice.question

    def init(self):
        self.enterContext(patch("amadeus.web_cost_reservation._today",return_value=date(2026,12,22)))
        return make(self.root)

    @staticmethod
    def req(t,review,i=1):
        return {"turn":t,"index":i,"consent":metered.SEGMENT_CONSENT,"planYuan":review["planYuan"],
                "estimateNano":review["parts"][i]["estimateNano"]}

    def test_profile_refuses_missing_consent_different_tier_or_workspace(self):
        ledger,_=self.init()
        opts=dict(workspace=WORKSPACE,api_key="never-real",soft_ledger=ledger,yuan=1,consent=soft.CONSENT,
                  preflight=lambda:True,enabled=True)
        for patch_ in (dict(consent=""),dict(enabled=False),dict(yuan=5),dict(workspace="ws-different"),dict(preflight=None)):
            with self.assertRaises(ValueError):metered.build_metered_speech(**{**opts,**patch_})
        self.assertEqual(ledger.status()["latestTicket"],0)

    def test_tls_frontend_soft_confirm_once_exact_body_and_one_authoritative_receipt(self):
        ledger,backend=self.init()
        calls=self.enterContext(wire(ledger))
        self.start(backend)
        _,t,review=self.question();req=self.req(t,review)
        self.assertEqual((review["mode"],review["planYuan"]),("beijing-soft",1))
        self.assertIsNone(review["parts"][0]["estimateNano"])
        for overrides in ({"consent":current.PAID_CONSENT},{"planYuan":5},{"estimateNano":0},{"extra":"private"}):
            self.c.api("current76/speak",{**req,**overrides},status=403)
        self.b.api("current76/speak",req,status=404)
        self.assertEqual((calls,ledger.status()["latestTicket"]),([],0))
        code,wav,_=self.c.call("/api/current76/speak",req)
        self.assertEqual(code,200);self.assertTrue(wav.startswith(b"RIFF"))
        self.c.api("current76/speak",req,status=409)
        self.assertEqual(len(calls),1)
        actual,pending=calls[0];self.assertEqual(pending,1)
        self.assertEqual(json.loads(actual)["input"],{"text":review["parts"][1]["ja"],"voice":"Maia","language_type":"Japanese"})
        s=soft.SoftBudget(ledger.path).status()
        self.assertEqual((s["ttsAttempts"],s["meteredTtsChars"],s["unresolved"],s["reportedUsageListPriceNano"]),(1,2,0,160000))

    def test_unmetered_valid_wave_never_released_and_no_followup_text_or_voice(self):
        ledger,backend=self.init()
        raw=sdk_sentence_stream().replace(b'"characters": 2',b'"not_confirmed": 2')
        calls=self.enterContext(wire(ledger,raw=raw));self.start(backend)
        _,t,view=self.question()
        self.assertEqual(self.c.api("current76/speak",self.req(t,view),status=409)["error"],"usage_needs_review")
        self.c.api("current76/speak",self.req(t,view,2),status=409)
        # Same AMS1 ledger stops otherwise valid (and unwired) text as well.
        text={"model":"qwen-flash","stream":False,"max_tokens":128,"n":1,"messages":[
            {"role":"system","content":"固定"},{"role":"user","content":"例"}],"enable_search":False,
              "enable_thinking":False,"response_format":{"type":"json_object"}}
        with self.assertRaisesRegex(ValueError,"unreconciled"):
            ledger.admit(ORIGIN+"/compatible-mode/v1/chat/completions",json.dumps(text).encode())
        self.assertEqual((ledger.status()["unresolved"],ledger.status()["ttsAttempts"],len(calls)),(1,1,1))

    def test_cancel_during_response_discards_and_latches_ticket_before_worker_returns(self):
        ledger,backend=self.init();started,release=Event(),Event()
        def stall():
            started.set();release.wait(4)
        calls=self.enterContext(wire(ledger,on_read=stall)); self.start(backend)
        _,t,view=self.question()
        with ThreadPoolExecutor(max_workers=1) as pool:
            job=pool.submit(self.c.call,"/api/current76/speak",self.req(t,view))
            try:
                self.assertTrue(started.wait(2))
                self.b.api("revoke",{"id":self.c.device})
                self.assertNotEqual(job.result(timeout=3)[0],200)
                self.assertEqual(ledger.status()["unresolved"],1)
            finally:release.set()
        self.assertEqual((len(calls),ledger.status()["meteredTtsChars"]),(1,0))

    def test_invalid_truncated_and_overcap_delivery_have_no_wave_or_refund(self):
        self.enterContext(patch("amadeus.web_cost_reservation._today",return_value=date(2026,12,22)))
        for raw in (sdk_sentence_stream()[:-15],sdk_sentence_stream().replace(b'"characters": 2',b'"characters": 999')):
            with TemporaryDirectory() as tmp:
                ledger,a=make(Path(tmp).resolve())
                with wire(ledger,raw=raw) as calls,self.assertRaises(ValueError):a.synthesize("こんにちは。",Event())
                self.assertEqual((len(calls),ledger.status()["unresolved"]),(1,1))

    def test_end_to_end_chunked_local_provider_tls_same_response(self):
        ledger,backend=self.init()
        observed=[]
        class Provider(BaseHTTPRequestHandler):
            protocol_version="HTTP/1.1"
            def log_message(self,*args): pass
            def do_POST(inner):
                observed.append((inner.path,inner.rfile.read(int(inner.headers["Content-Length"])),
                                 ledger.status()["unresolved"]))
                inner.send_response(200);inner.send_header("Content-Type","text/event-stream")
                inner.send_header("Transfer-Encoding","chunked");inner.end_headers()
                raw=sdk_sentence_stream()
                for i in range(0,len(raw),23):
                    b=raw[i:i+23]
                    inner.wfile.write(("%x\r\n"%len(b)).encode()+b+b"\r\n")
                inner.wfile.write(b"0\r\n\r\n");inner.wfile.flush()
        server=ThreadingHTTPServer(("127.0.0.1",0),Provider)
        ctx=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER);ctx.load_cert_chain(self.cert,self.key)
        server.socket=ctx.wrap_socket(server.socket,server_side=True)
        th=Thread(target=server.serve_forever,daemon=True);th.start()
        real=http.client.HTTPSConnection
        def mapped(host,port,*,timeout,context):
            self.assertEqual(("https://"+host,port),(ORIGIN,443))  # production destination is priced and pinned
            return real("127.0.0.1",server.server_port,timeout=timeout,context=self.ctx)
        try:
            self.start(backend)
            _,t,view=self.question()
            with patch("amadeus.web_cloud_tts.http",SimpleNamespace(client=SimpleNamespace(HTTPSConnection=mapped))):
                code,wav,_=self.c.call("/api/current76/speak",self.req(t,view))
            self.assertEqual(code,200);self.assertTrue(wav.startswith(b"RIFF"))
            self.assertEqual(len(observed),1)
            self.assertEqual(observed[0],(current.TTS_PATH,current._DailySpeech._approved_bytes(view["parts"][1]["ja"]),1))
            self.assertEqual((ledger.status()["meteredTtsChars"],ledger.status()["unresolved"]),(2,0))
        finally:server.shutdown();server.server_close();th.join(2)
