"""Explicit admin edge rehearsal only. No public listener or real QQ/API."""
from base64 import b64encode
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from amadeus.web_admin_preview import open_admin_preview
from research.clients.web_host_smoke import Client,make_certificate
from research.clients.web_tls_fixture import _openssl_bin
from tests.test_web_transport import _serve
from tests.test_web_ip_edge import _running_ip_edge,NGINX,OPENSSL
from tests.test_qq_catalog179 import png

@unittest.skipUnless(sys.platform.startswith("linux") and hasattr(os,"geteuid") and os.geteuid()!=0 and NGINX and OPENSSL,"requires non-root Linux with nginx and openssl")
class AdminEdgeTests(unittest.TestCase):
    def test_explicit_edge_exact_auth_and_staged_image(self):
        with TemporaryDirectory(prefix="amadeus-admin-edge-") as tmp:
            root=Path(tmp).resolve();cert,key=make_certificate(_openssl_bin(),root)
            password="synthetic-admin-edge-201"
            with open_admin_preview(root,password,cert,key) as (s,_),_serve(s):
                off=root/"edge-off";off.mkdir(0o700)
                with _running_ip_edge(off,s.server_port,cert) as (port,trust):
                    c=Client(port,trust);c.login(password,"default closed")
                    self.assertEqual(c.call("/admin")[0],404)
                    self.assertEqual(c.call("/api/admin/status",{})[0],404)
                on=root/"edge-on";on.mkdir(0o700)
                with _running_ip_edge(on,s.server_port,cert,enable_admin=True) as (port,trust):
                    c=Client(port,trust);self.assertEqual(c.call("/admin")[0],401)
                    c.login(password,"explicit synthetic admin")
                    self.assertEqual(c.call("/admin")[0],200)
                    self.assertEqual(c.call("/admin/css")[0],404)
                    self.assertEqual(c.call("/api/admin/not-real",{})[0],404)
                    csrf=c.csrf;c.csrf="";self.assertEqual(c.call("/api/admin/status",{})[0],403);c.csrf=csrf
                    wrong=c.origin;c.origin="https://example.invalid"
                    self.assertEqual(c.call("/api/admin/status",{})[0],403);c.origin=wrong
                    rev=c.api("admin/stickers",{"action":"list"})["revision"]
                    request={"action":"add","revision":rev,"id":"fixture_smile","label":"合成图片","mime":"image/png","data":b64encode(png()).decode()}
                    self.assertEqual(c.call("/api/admin/stickers",request)[0],403)
                    c.api("admin/unlock",{"password":password})
                    d=c.api("admin/stickers",request)
                    self.assertTrue(d["pending"]);self.assertEqual(d["active"],[])
                    self.assertTrue(c.api("admin/stickers",{"action":"preview","id":"fixture_smile","view":"draft"})["data"])
