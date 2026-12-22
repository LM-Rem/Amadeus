from http.client import HTTPConnection
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from amadeus import web_avatar_lab as lab
from amadeus.web_avatar_preflight import ModelAssets
from tests.test_web_transport import _serve


class IsolatedLab(TestCase):
    def setUp(self):
        self.tm = Path(self.enterContext(TemporaryDirectory()))
        self.password = "test-only-private-avatar-61"

    def host(self, enabled):
        synthetic = lab.Media(ModelAssets({"model.model3.json": ("application/json", b'{"Version":3}')}),
                              {"": ("text/html; charset=utf-8", b"test iframe")})
        with patch.object(lab, "load_media", return_value=synthetic if enabled else None):
            server = self.enterContext(_serve(lab.make_http_server(self.tm/"db.sqlite3", self.password)))
        self.addCleanup(server.replica.stop)
        return server

    def call(self, s, key, body=None, cookie=None, csrf=None, origin=None):
        c = HTTPConnection("127.0.0.1", s.server_port, timeout=4)
        hdr = {}
        if origin is not None: hdr["Origin"] = origin
        if cookie: hdr["Cookie"] = cookie
        if csrf: hdr["X-CSRF-Token"] = csrf
        b = None
        if body is not None:
            b=json.dumps(body).encode()
            hdr["Content-Type"]="application/json"
            hdr.setdefault("Origin", s.origin)
        try:
            c.request("GET" if b is None else "POST", key, body=b, headers=hdr)
            r=c.getresponse();return r.status,dict(r.getheaders()),r.read()
        finally: c.close()

    def login(self,s,name):
        code,h,raw=self.call(s,"/api/login",{"password":self.password,"device_name":name})
        self.assertEqual(code,200)
        d=json.loads(raw)
        return h["Set-Cookie"].split(";",1)[0],d["csrf"]

    def test_disabled_and_invalid_material_never_served(self):
        self.assertIsNone(lab.load_media(None,None))
        with self.assertRaises(ValueError): lab.load_media(self.tm,None)
        with self.assertRaises(ValueError): lab.load_media(self.tm,self.tm)
        s=self.host(False);cookie,_=self.login(s,"no model")
        self.assertFalse(json.loads(self.call(s,"/api/voice",cookie=cookie)[2])["avatar"])
        self.assertEqual(self.call(s,"/api/voice/avatar/",cookie=cookie)[0],404)

    def test_tls_entry_uses_private_secure_cookie_and_isolated_store(self):
        import ssl
        from http.client import HTTPSConnection
        from amadeus.web_unified import UnifiedPair
        from research.clients.web_host_smoke import make_certificate
        from tests.test_web_lan import _OPENSSL
        if not _OPENSSL: self.skipTest("need local openssl fixture certificate")
        cert,key=make_certificate(_OPENSSL,self.tm)
        db=self.tm/"fixture-tls.db"
        with _serve(lab.make_server(db,self.password,cert,key)) as s:
            ctx=ssl.create_default_context(cafile=str(cert))
            conn=HTTPSConnection("127.0.0.1",s.server_port,context=ctx,timeout=4)
            try:
                conn.request("POST","/api/login",body=json.dumps({"password":self.password,"device_name":"lab https"}),
                             headers={"Origin":s.origin,"Content-Type":"application/json"})
                r=conn.getresponse();r.read()
                self.assertEqual(r.status,200)
                self.assertTrue(r.headers["Set-Cookie"].startswith("__Host-amadeus_avatar_lab_"))
                self.assertIn("; Secure",r.headers["Set-Cookie"])
            finally:
                conn.close()
        s.replica.stop()
        with self.assertRaises((ValueError,RuntimeError)):
            UnifiedPair(db,"cloud")

    def test_live_cookie_and_csrf_separate_withdrawal(self):
        s=self.host(True)
        self.assertEqual(s.server_address[0],"127.0.0.1")
        route="/api/voice/avatar/model/model.model3.json"
        for k in (route,"/api/voice/avatar/","/api/voice/avatar/vendor/pixi.min.js"):
            self.assertEqual(self.call(s,k)[0],404)
        cookie,csrf=self.login(s,"test A")
        self.assertEqual(self.call(s,route,cookie=cookie,origin="https://other.test")[0],403)
        self.assertEqual(self.call(s,"/api/voice/avatar/model/../runtime.js",cookie=cookie)[0],404)
        status,h,data=self.call(s,route,cookie=cookie);self.assertEqual(status,200)
        self.assertEqual(json.loads(data)["Version"],3)
        self.assertEqual(h["Cache-Control"],"private, no-store");self.assertEqual(h["Vary"],"Cookie")
        self.assertIn("frame-ancestors 'self'",h["Content-Security-Policy"])
        self.assertEqual(self.call(s,"/api/logout",{},cookie)[0],403)
        self.assertEqual(self.call(s,"/api/logout",{},cookie,csrf)[0],200)
        self.assertEqual(self.call(s,route,cookie=cookie)[0],404)
        a,csrf=self.login(s,"test A");b,_=self.login(s,"test B")
        d=json.loads(self.call(s,"/api/devices",cookie=a)[2])["devices"]
        victim=next(x["id"] for x in d if x["name"]=="test B")
        self.assertEqual(self.call(s,"/api/revoke",{"id":victim},a,csrf)[0],200)
        self.assertEqual(self.call(s,route,cookie=b)[0],404)
        self.assertEqual(self.call(s,route,cookie=a)[0],200)
