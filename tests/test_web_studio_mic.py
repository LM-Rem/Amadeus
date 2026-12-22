"""Studio-only regression: revoke a submitted local draft without storing its output."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from http.client import HTTPSConnection
from pathlib import Path
import ssl
from tempfile import TemporaryDirectory
from threading import Event
from unittest import TestCase, skipUnless

from amadeus import web_studio
from research.clients.web_host_smoke import Client, make_certificate
from tests.test_web_lan import _OPENSSL
from tests.test_web_transport import _serve


@skipUnless(_OPENSSL, "temporary studio fixture requires OpenSSL")
class StudioMicTests(TestCase):
    def test_second_login_revokes_during_local_decode(self):
        root = Path(self.enterContext(TemporaryDirectory(prefix="amadeus-studio-mic-")))
        cert, key = make_certificate(_OPENSSL, root)
        trust = ssl.create_default_context(cafile=str(cert))
        password = "independent-test-session-68"
        decoding, finish = Event(), Event()

        def local_asr(samples, sample_rate):
            self.assertEqual((len(samples), sample_rate), (80, 16000))
            decoding.set()
            finish.wait(5)
            return "must never be delivered"

        server = web_studio.make_server(root / "fresh.db", password, cert=cert, key=key, transcriber=local_asr)
        self.addCleanup(server.replica.stop)
        self.enterContext(_serve(server))
        a, b = (Client(server.server_port, trust) for _ in range(2))
        a.login(password, "Synthetic recorder")
        b.login(password, "Synthetic owner")

        def upload(**extra):
            with closing(HTTPSConnection("127.0.0.1", server.server_port, context=trust, timeout=5)) as c:
                c.request("POST", "/api/mic/transcribe", bytes(160), {"Origin": server.origin, "Cookie": a.cookie,
                          "X-CSRF-Token": a.csrf, "Content-Type": "application/octet-stream", **extra})
                r = c.getresponse()
                return r.status, r.read()

        self.assertEqual(upload(**{"X-CSRF-Token": ""})[0], 403)
        self.assertEqual(upload(Origin="https://other.invalid")[0], 403)
        self.assertEqual(upload(Forwarded="proto=https")[0], 403)
        self.assertFalse(decoding.is_set())
        with ThreadPoolExecutor(max_workers=1) as pool:
            req = pool.submit(upload)
            try:
                self.assertTrue(decoding.wait(3))
                self.assertEqual(upload()[0], 429)
                b.api("revoke", {"id": a.device})
            finally:
                finish.set()
            status, payload = req.result(5)
        self.assertEqual(status, 401)
        self.assertNotIn(b"delivered", payload)
        self.assertEqual(b.api("state")["messages"], [])
