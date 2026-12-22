"""Check the real Studio factory and TLS socket with synthetic (never distributed) assets."""
from contextlib import closing
from http.client import HTTPSConnection
import json
from pathlib import Path
import ssl
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless
from unittest.mock import patch

from amadeus import web_studio, web_studio_avatar
from amadeus.web_avatar_lab import Media
from amadeus.web_avatar_preflight import ModelAssets
from research.clients.web_host_smoke import make_certificate
from tests.test_web_lan import _OPENSSL
from tests.test_web_transport import _serve


@skipUnless(_OPENSSL, "local OpenSSL is needed for the fixture certificate")
class PrivateStudioAvatar(TestCase):
    password = "only-for-a-synthetic-studio-account"
    base = "/api/voice/avatar/"
    part = base + "model/model.model3.json"

    def setUp(self):
        self.temp = Path(self.enterContext(TemporaryDirectory()))
        self.cert, self.key = make_certificate(_OPENSSL, self.temp)
        self.trust = ssl.create_default_context(cafile=str(self.cert))

    def host(self):
        # Real service/factory/login and lifecycle. Only substitute the (unshipped) media bytes.
        media = Media(ModelAssets({"model.model3.json": ("application/json", b'{"Version":3}')}), {})
        with patch.object(web_studio, "load_media", return_value=media):
            self.s = web_studio.make_server(self.temp/"studio.sqlite3", self.password, cert=self.cert,
                                            key=self.key, model_root=self.temp/"model", runtime_root=self.temp/"runtime")
        self.addCleanup(self.s.replica.stop)
        self.enterContext(_serve(self.s))

    def call(self, path, body=None, *, cookie=None, csrf=None, extra=None):
        with closing(HTTPSConnection("127.0.0.1", self.s.server_port, context=self.trust, timeout=5)) as conn:
            headers = {}
            if cookie: headers["Cookie"] = cookie
            if csrf: headers["X-CSRF-Token"] = csrf
            b = None
            if body is not None:
                headers.update(Origin=self.s.origin, **{"Content-Type": "application/json"})
                b = json.dumps(body).encode()
            headers.update(extra or {})
            conn.request("GET" if b is None else "POST", path, body=b, headers=headers)
            response = conn.getresponse()
            return response.status, response.headers, response.read()

    def login(self, name):
        code, hdr, b = self.call("/api/login", {"password":self.password, "device_name":name})
        self.assertEqual(code, 200)
        self.assertIn("; Secure", hdr["Set-Cookie"])
        return hdr["Set-Cookie"].split(";",1)[0], json.loads(b)["csrf"]

    def test_opt_in_only_with_tls(self):
        self.assertIsNone(web_studio_avatar.load_media(None,None))
        with self.assertRaises(ValueError):
            web_studio.make_server(self.temp/"no.db", self.password, model_root=self.temp,
                                   runtime_root=self.temp)
        self.assertFalse((self.temp/"no.db").exists())

    def test_origin_headers_and_live_auth_for_every_asset(self):
        self.host()
        self.assertIsInstance(self.s.RequestHandlerClass, type)
        self.assertTrue(issubclass(self.s.RequestHandlerClass, web_studio_avatar.StudioAvatarMixin))
        self.assertEqual(self.call(self.part)[0], 404)
        cookie, csrf = self.login("one")
        self.assertEqual(self.call("/studio",cookie=cookie)[0], 200)
        self.assertTrue(json.loads(self.call("/api/voice",cookie=cookie)[2])["avatar"])
        code,h,data = self.call(self.part, cookie=cookie)
        self.assertEqual((code,json.loads(data)), (200,{"Version":3}))
        self.assertEqual(h["Cache-Control"], "private, no-store")
        self.assertEqual(h["Vary"], "Cookie")
        self.assertEqual(h["Cross-Origin-Resource-Policy"], "same-origin")
        self.assertIn("frame-ancestors 'self'", h["Content-Security-Policy"])
        self.assertEqual(self.call(self.part,cookie=cookie,extra={"Origin":"https://elsewhere.test"})[0],403)
        self.assertEqual(self.call(self.part,cookie=cookie,extra={"X-Forwarded-Host":"outside.test"})[0],403)
        self.assertEqual(self.call("/api/logout",{},cookie=cookie,csrf=csrf)[0],200)
        self.assertEqual(self.call(self.part,cookie=cookie)[0],404)

    def test_revocation_takes_effect_without_next_page_visit(self):
        self.host()
        admin, csrf = self.login("administrator")
        current, _ = self.login("cancel this")
        devices = json.loads(self.call("/api/devices",cookie=admin)[2])["devices"]
        victim = next(x["id"] for x in devices if x["name"] == "cancel this")
        self.assertEqual(self.call("/api/revoke",{"id":victim},cookie=admin,csrf=csrf)[0],200)
        self.assertEqual(self.call(self.part,cookie=current)[0],404)
        self.assertEqual(self.call(self.part,cookie=admin)[0],200)
