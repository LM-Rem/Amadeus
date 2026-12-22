"""Isolated, real TLS and HTTP exchange with one synthetic local endpoint and real #97 files."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import date
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
import json
from pathlib import Path
import ssl
from tempfile import TemporaryDirectory
from threading import Event, Thread
import unittest
from unittest.mock import patch
import wave

from amadeus import web_qwen_audio31 as codec, web_qwen38_text as text_codec
from amadeus.web_successor_loopback import LoopbackTLS, ORIGIN, Stopped
from amadeus.web_successor_voice import FixtureVoice, PROFILE
from research.clients.web_host_smoke import make_certificate
from tests.test_web_lan import _OPENSSL
from tests.test_web_qwen_audio31 import encode, sentence, final

JA = "確認します。"
GOOD = encode(sentence()+[final()])
DAY = date(2026,12,22)


@contextmanager
def endpoint(cert, key, reply=GOOD, *, stall=False, status=200, content_type="text/event-stream",
             truncated_length=False):
    entered, resume, attempts = Event(), Event(), []
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        def log_message(self, *args): pass
        def do_POST(self):
            n = int(self.headers["Content-Length"])
            attempts.append((self.path, dict(self.headers), self.rfile.read(n)))
            entered.set()
            if stall:
                resume.wait(6)
            try:
                self.send_response(status)
                self.send_header("Content-Type", content_type)
                if status == 307: self.send_header("Location","https://example.invalid/never-follow")
                if truncated_length:
                    self.send_header("Content-Length", str(len(reply)+7))
                else:
                    self.send_header("Transfer-Encoding", "chunked")
                self.send_header("Connection", "close")
                self.end_headers()
                if truncated_length:
                    self.wfile.write(reply)
                else:
                    for i in range(0,len(reply),37):
                        part=reply[i:i+37]
                        self.wfile.write(("%x\r\n"%len(part)).encode()+part+b"\r\n")
                    self.wfile.write(b"0\r\n\r\n")
                self.wfile.flush()
            except (OSError, ssl.SSLError):
                pass  # fixture client intentionally stopped mid-read
    server = ThreadingHTTPServer(("127.0.0.1",0), Handler)
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(cert,key)
    server.socket = ctx.wrap_socket(server.socket,server_side=True)
    worker=Thread(target=server.serve_forever,kwargs={"poll_interval":.02},daemon=True)
    worker.start()
    try:
        yield server.server_port, entered, resume, attempts
    finally:
        resume.set()
        server.shutdown()
        server.server_close()
        worker.join(3)


@unittest.skipUnless(_OPENSSL,"isolated fixture TLS requires openssl")
class SuccessorVoiceTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.certfolder=TemporaryDirectory()
        cls.addClassCleanup(cls.certfolder.cleanup)
        cls.cert, cls.key=make_certificate(_OPENSSL,Path(cls.certfolder.name))
        cls.ca=cls.cert.read_text("ascii")

    def setUp(self):
        self.enterContext(patch("amadeus.web_successor_budget._today", return_value=DAY))

    def ledger(self):
        from tests.successor_budget_fixture import make_ledger
        root=Path(self.enterContext(TemporaryDirectory()))
        return make_ledger(root,workspace="ws-fixture",yuan=1)

    def voice(self, ledger, port, timeout=6):
        return FixtureVoice(ledger=ledger, transport=LoopbackTLS(port,self.ca), profile=PROFILE,
                            timeout=timeout)

    def confirm_locked(self, ledger, port, attempts):
        from amadeus.web_successor_budget import SuccessorLedger
        fresh = SuccessorLedger(ledger.path)
        with self.assertRaisesRegex(Stopped,"successor_denied"):
            self.voice(fresh,port).synthesize(JA,Event())
        text = text_codec.prepare(workspace="ws-fixture",model=text_codec.MODEL,region=text_codec.REGION,
                                  current_text="看看纸。",consent=text_codec.CONSENT)
        with self.assertRaises(ValueError):
            fresh.admit(ORIGIN+text_codec.PATH, text.body)
        self.assertEqual(len(attempts),1)

    def test_real_tls_chunked_once_with_exact_receipt_after_restart(self):
        from amadeus.web_successor_budget import SuccessorLedger
        ledger=self.ledger()
        with endpoint(self.cert,self.key) as (port,_,__,seen):
            wav=self.voice(ledger,port).synthesize(JA,Event())
        self.assertEqual(len(seen),1)
        path,headers,body=seen[0]
        self.assertEqual(path,codec.PATH)
        self.assertEqual(headers["X-DashScope-SSE"],"enable")
        self.assertTrue(headers["Host"].startswith("127.0.0.1:"))
        self.assertNotIn("Authorization",headers)
        self.assertEqual(body,codec.build_request("ws-fixture",JA).body)
        self.assertEqual(json.loads(body)["input"]["language_hints"],["ja"])
        with wave.open(io.BytesIO(wav)) as stream:
            self.assertEqual((stream.getframerate(),stream.getnchannels(),stream.getsampwidth(),
                              stream.readframes(32)),(24000,1,2,b"\x01\x00\xfe\xff"))
        s=SuccessorLedger(ledger.path).status()
        self.assertEqual((s["unresolved"],s["ttsAttempts"],s["meteredTtsInputTokens"],
                          s["meteredTtsOutputTokens"],s["reportedUsageListPriceNano"]),(0,1,11,30,376500))

    def test_cancel_before_start_never_connects_or_charges(self):
        ledger=self.ledger()
        with endpoint(self.cert,self.key) as (port,_,__,seen):
            cancel=Event();cancel.set()
            with self.assertRaisesRegex(Stopped,"successor_cancelled"):
                self.voice(ledger,port).synthesize(JA,cancel)
            self.assertEqual(seen,[])
        self.assertEqual(ledger.status()["ttsAttempts"],0)

    def test_inflight_cancel_and_concurrent_click_do_not_send_twice(self):
        ledger=self.ledger()
        with endpoint(self.cert,self.key,stall=True) as (port,received,resume,seen), ThreadPoolExecutor(1) as pool:
            cancel=Event()
            backend=self.voice(ledger,port)
            future=pool.submit(backend.synthesize,JA,cancel)
            self.assertTrue(received.wait(5))
            with self.assertRaisesRegex(Stopped,"successor_busy"):
                backend.synthesize(JA,Event())
            cancel.set()
            try:
                with self.assertRaisesRegex(Stopped,"successor_cancelled"):
                    future.result(4)
                self.assertTrue(ledger.status()["unresolved"])
                self.confirm_locked(ledger,port,seen)
            finally: resume.set()
        self.assertEqual(ledger.status()["reportedUsageListPriceNano"],0)

    def test_local_expiry_while_provider_waits_keeps_dispute(self):
        ledger=self.ledger()
        clock=[500.]
        self.enterContext(patch("amadeus.web_successor_loopback.monotonic",side_effect=lambda:clock[0]))
        with endpoint(self.cert,self.key,stall=True) as (port,received,resume,seen), ThreadPoolExecutor(1) as pool:
            backend=self.voice(ledger,port,timeout=30)
            future=pool.submit(backend.synthesize,JA,Event())
            self.assertTrue(received.wait(6))
            clock[0]+=31  # deadline only after a verified POST, not a scheduler race
            try:
                with self.assertRaisesRegex(Stopped,"successor_failed"): future.result(4)
                self.confirm_locked(ledger,port,seen)
            finally: resume.set()

    def test_cancellation_after_valid_settlement_stops_sound_without_refund(self):
        from amadeus.web_successor_budget import SuccessorLedger
        ledger=self.ledger()
        cancel=Event()
        original=SuccessorLedger.settle
        def settled(instance,ticket,usage,**options):
            value=original(instance,ticket,usage,**options)
            cancel.set()
            return value
        with patch.object(SuccessorLedger,"settle",settled),endpoint(self.cert,self.key) as (port,_,__,seen):
            with self.assertRaisesRegex(Stopped,"successor_cancelled"):
                self.voice(ledger,port).synthesize(JA,cancel)
            self.assertEqual(len(seen),1)
        s=SuccessorLedger(ledger.path).status()
        self.assertEqual((s["unresolved"],s["ttsAttempts"],s["reportedUsageListPriceNano"]),(0,1,376500))

    def test_broken_or_conflicting_receipt_locks_both_modalities(self):
        bad=sentence()+[final()]
        bad[-1]["usage"]["total_tokens"]+=1
        for reply, opts in ((encode(sentence()),{}),(encode(bad),{}),(GOOD,{"truncated_length":True}),
                            (b"synthetic",{"status":307}),(GOOD,{"content_type":"application/json"})):
            with self.subTest(opts=opts),endpoint(self.cert,self.key,reply,**opts) as (port,_,__,seen):
                ledger=self.ledger()
                with self.assertRaises(Stopped):
                    self.voice(ledger,port).synthesize(JA,Event())
                self.assertTrue(ledger.status()["unresolved"])
                self.confirm_locked(ledger,port,seen)

    def test_valid_provider_overrun_retained_and_paused_not_disputed(self):
        ledger=self.ledger()
        raw=encode(sentence(ticks=(11,700))+[final(a=11,b=700)])
        with endpoint(self.cert,self.key,raw) as (port,_,__,seen):
            with self.assertRaisesRegex(Stopped,"successor_review"):
                self.voice(ledger,port).synthesize(JA,Event())
            s=ledger.status()
            self.assertTrue(s["auditHold"])
            self.assertEqual((s["meteredTtsOutputTokens"],s["reportedUsageListPriceNano"]),(700,8416500))
            self.confirm_locked(ledger,port,seen)

    def test_profile_offline_and_foreign_tls_anchor_sends_no_post(self):
        ledger=self.ledger()
        other=Path(self.enterContext(TemporaryDirectory()))
        other_cert,_=make_certificate(_OPENSSL,other)
        with endpoint(self.cert,self.key) as (port,_,__,seen):
            transport=LoopbackTLS(port,other_cert.read_text("ascii"))
            with self.assertRaises(Stopped):
                FixtureVoice(ledger=ledger,transport=transport,profile="live")
            self.assertEqual(ledger.status()["ttsAttempts"],0)
            with self.assertRaises(Stopped):
                FixtureVoice(ledger=ledger,transport=transport,profile=PROFILE).synthesize(JA,Event())
            self.assertEqual(seen,[])
            # Admission precedes even the local handshake; conservatively requires review.
            self.assertEqual(ledger.status()["ttsAttempts"],1)
            self.assertTrue(ledger.status()["unresolved"])


if __name__ == "__main__":
    unittest.main()

