"""Real loopback TLS; use generated PCM and a synthetic local recognizer, no audio device."""
from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPSConnection
import json
from pathlib import Path
import ssl
from tempfile import TemporaryDirectory
from threading import Event
from unittest import TestCase, skipUnless

from amadeus import web_mic_draft as mic
from research.clients.web_host_smoke import Client, make_certificate
from tests.test_web_lan import _OPENSSL
from tests.test_web_transport import _serve


@skipUnless(_OPENSSL, "temporary TLS fixture requires OpenSSL")
class MicDraftTests(TestCase):
    def setUp(self):
        self.tmp = Path(self.enterContext(TemporaryDirectory(prefix="amadeus-mic62-")))
        self.cert, self.key = make_certificate(_OPENSSL, self.tmp)
        self.ctx = ssl.create_default_context(cafile=str(self.cert))
        self.password = "synthetic-browser-mic-only"
        self.pair = mic.MicPair(self.tmp / "fixture.db", "pc")
        self.addCleanup(self.pair.stop)

    def serve(self, decoder=None):
        self.server = self.enterContext(_serve(mic.make_browser(self.pair, self.password, self.cert, self.key,
                                                                 transcriber=decoder)))
        self.c = Client(self.server.server_port, self.ctx)

    def raw(self, path, body=None, *, csrf=True, origin=None, declared=None):
        conn = HTTPSConnection("127.0.0.1", self.server.server_port, context=self.ctx, timeout=4)
        headers = {"Cookie": self.c.cookie}
        if body is not None:
            headers.update({"Content-Type": "application/octet-stream", "Origin": self.c.origin if origin is None else origin})
            if csrf:
                headers["X-CSRF-Token"] = self.c.csrf
        if declared is not None:
            headers["Content-Length"] = str(declared)
        try:
            conn.request("GET" if body is None else "POST", path, body, headers)
            res = conn.getresponse()
            data = res.read()
            return res.status, dict(res.getheaders()), data
        finally:
            conn.close()

    def test_preview_off_by_default_scope_and_session(self):
        self.serve()
        self.assertEqual(self.server.server_address[0], "127.0.0.1")
        self.assertIn("microphone=()", self.raw("/")[1]["Permissions-Policy"])
        for path in ("/mic", "/mic-input.js"):
            self.assertEqual(self.raw(path)[0], 401)
        self.c.login(self.password, "Fixture")
        code, headers, body = self.raw("/mic")
        self.assertEqual(code, 200)
        self.assertIn("microphone=(self)", headers["Permissions-Policy"])
        self.assertIn("camera=()", headers["Permissions-Policy"])
        self.assertEqual(headers["Cache-Control"], "no-store")
        self.assertIn(b'data-asr="off"', body)
        self.assertEqual(self.raw("/api/mic/transcribe", b"\0\0")[0], 404)
        self.assertEqual(self.c.api("state")["messages"], [])

    def test_only_confirmed_pcm_returns_ephemeral_text_and_not_chat(self):
        received = []
        def decoder(samples, rate):
            received.append((len(samples), tuple(samples[:2]), rate))
            return "  synthetic local draft  "
        self.serve(decoder)
        self.c.login(self.password, "Fixture")
        pcm = b"\x00\x80\x00\x40" * 800
        for params, code in [({"csrf": False}, 403), ({"origin": "https://example.invalid"}, 403)]:
            self.assertEqual(self.raw("/api/mic/transcribe", pcm, **params)[0], code)
        self.assertEqual(self.raw("/api/mic/transcribe", b"\0")[0], 400)
        self.assertEqual(self.raw("/api/mic/transcribe", b"", declared=mic._MAX + 2)[0], 413)
        self.assertEqual(received, [])
        code, headers, body = self.raw("/api/mic/transcribe", pcm)
        self.assertEqual((code, json.loads(body)), (200, {"draft": "synthetic local draft"}))
        self.assertEqual(headers["Cache-Control"], "no-store")
        self.assertEqual(received, [(1600, (-1.0, .5), 16000)])
        self.assertEqual(self.c.api("state")["messages"], [])

    def test_revocation_withholds_result_during_in_flight_recognition(self):
        entered, release = Event(), Event()
        def decoder(*_):
            entered.set()
            release.wait(3)
            return "must not survive revocation"
        self.serve(decoder)
        session = self.c.login(self.password, "Draft")
        other = Client(self.server.server_port, self.ctx)
        other.login(self.password, "Other")
        with ThreadPoolExecutor(max_workers=1) as ex:
            future = ex.submit(self.raw, "/api/mic/transcribe", b"\0\0")
            try:
                self.assertTrue(entered.wait(2))
                self.assertEqual(self.raw("/api/mic/transcribe", b"\0\0")[0], 429)
                other.api("revoke", {"id": session["device_id"]})
            finally:
                release.set()
            status, _, raw = future.result(3)
            self.assertEqual(status, 401)
            self.assertNotIn(b"must not survive", raw)
        self.assertEqual(other.api("state")["messages"], [])

