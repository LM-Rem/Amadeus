"""Protected AMF1 routes and privacy policy, without loading private model bytes."""
from base64 import b64encode
from contextlib import closing
from hashlib import sha256
from http.client import HTTPSConnection
import json
from pathlib import Path
import re
import ssl
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless

from amadeus import web_current_speech as speech, web_daily_avatar as avatar, web_provider_service as profile, web_unified
from amadeus.web_cloud_budget import RequestBudget
from research.clients.web_host_smoke import Client, make_certificate
from tests.test_web_lan import _OPENSSL
from tests.test_web_transport import _serve


class DailyAvatarBytes(TestCase):
    def test_frame_has_pinned_bootstrap_and_no_http_network_api_or_same_origin(self):
        html, policy=avatar._frame()
        js=re.search(b"<script>(.*?)</script>",html,re.S)[1]
        digest=b64encode(sha256(js).digest()).decode()
        self.assertIn("'sha256-"+digest+"'",policy)
        for required in ("default-src 'none'", "sandbox allow-scripts", "connect-src blob:",
                         "form-action 'none'", "frame-ancestors 'self'"):
            self.assertIn(required,policy)
        self.assertNotIn("allow-same-origin",policy)
        self.assertNotIn(b"__PINS__",js)
        self.assertNotIn(b"fetch(",js)
        pins=json.loads((avatar.ROOT/"pins.json").read_bytes())
        self.assertEqual((len(pins["model"]),len(pins["runtime"])),(30,3))
        self.assertTrue(all(re.fullmatch(r"[0-9a-f]{64}",h) for g in pins.values() for h in g.values()))


@skipUnless(_OPENSSL,"temporary TLS fixture requires OpenSSL")
class DailyAvatarHTTP(TestCase):
    def test_authorized_scaffold_never_becomes_an_upload_or_asset_server(self):
        root=Path(self.enterContext(TemporaryDirectory(prefix="amadeus-avatar86-")))
        cert,key=make_certificate(_OPENSSL,root);ctx=ssl.create_default_context(cafile=str(cert))
        pair=profile._Pair(root/"amf1.db","cloud");self.addCleanup(pair.stop)
        s=web_unified.make_browser(pair,"unique-synthetic-86-use",cert,key,0,local_memory=False)
        self.addCleanup(s.server_close);s.RequestHandlerClass=profile._Handler;s.provider_enabled=False
        budget=RequestBudget.create(root/"budget.db",daily=2,monthly=5)
        self.enterContext(speech.mount(s,budget));self.enterContext(avatar.mount(s));self.enterContext(_serve(s))
        c=Client(s.server_port,ctx)

        def raw(path,method="GET",extra=None):
            h={"Cookie":c.cookie,**(extra or {})}
            with closing(HTTPSConnection("127.0.0.1",s.server_port,context=ctx,timeout=3)) as conn:
                conn.request(method,path,headers=h);r=conn.getresponse()
                return r.status,dict(r.getheaders()),r.read()
        for path in ("/current76",avatar.BRIDGE,avatar.FRAME):
            self.assertEqual(raw(path)[0],401)
        self.assertNotIn(b"avatar86",raw("/")[2])
        c.login("unique-synthetic-86-use","Synthetic owner")
        code,headers,page=raw("/current76")
        self.assertEqual(code,200);self.assertIn(avatar.BRIDGE.encode(),page)
        self.assertIn("frame-src 'self'",headers["Content-Security-Policy"])
        self.assertNotIn("unsafe-eval",headers["Content-Security-Policy"])
        code,headers,body=raw(avatar.FRAME)
        self.assertEqual(code,200);self.assertIn("no-store",headers["Cache-Control"])
        self.assertIn("sandbox allow-scripts",headers["Content-Security-Policy"])
        self.assertTrue(all(raw(path)[0]==404 for path in ("/avatar86/model.moc3",avatar.FRAME+"?asset=role")))
        self.assertEqual(raw(avatar.FRAME,"POST",{"Origin":s.origin})[0],404)
        self.assertEqual(raw(avatar.BRIDGE,extra={"X-Forwarded-For":"127.0.0.1"})[0],404)
        c.api("logout",{})
        self.assertEqual(raw(avatar.FRAME)[0],401)
