"""#313 actual Nginx opt-in paid quote and ASR, one shared signed Web+QQ mount.

All upstream providers/QQ/worker model results are the existing synthetic
fixtures. The worker reaches the actual loopback backend directly, not Nginx.
"""
from contextlib import ExitStack,closing
from http.client import HTTPSConnection
import json,os,re,shutil,ssl,sys,unittest
from types import SimpleNamespace as NS
from unittest import mock
from uuid import uuid4

from tests import test_web_formal_ip_edge306 as baseline
from tests.test_web_formal_ip_edge306 import (edge,LOOPBACK,Client,nginx_binary,running_edge)
from research.clients.web_amf2_runtime213 import Browser as OriginalBrowser

CONSENT="recognize-current-pcm-draft-only"
DENY="camera=(), microphone=(), geolocation=()"
MIC="camera=(), microphone=(self), geolocation=()"


class Render313(unittest.TestCase):
    def test_independent_optins_exact_shared_paths_and_bounds(self):
        from amadeus.web_live_providers import MAX_PCM_BYTES
        self.assertEqual(edge.ASR_MAX_BYTES,MAX_PCM_BYTES)
        opts=dict(profile="shared-pc",loopback_rehearsal=True)
        for paid,asr in ((False,False),(True,False),(False,True),(True,True)):
            conf=edge.render(LOOPBACK,18443,19444,paid_web=paid,asr=asr,**opts)
            got,post=edge.routes("shared-pc",paid_web=paid,asr=asr)
            baseline.Render306.assert_routes(self,conf,got,post)
            self.assertEqual(got,edge.BASE_GET+(edge.FORMAL_GET if paid else ()))
            self.assertEqual(post,edge.BASE_POST+edge.SHARED_POST+(edge.SHARED_PAID_POST if paid else ())+((edge.ASR,) if asr else ()))
            for forbidden in (edge.WORKER,"/api/formal-web/text","/api/formal-web/speech","/api/formal-web/stop","/api/live/private","/api/live/vision","/api/admin","/api/qq/","/api/sync/"):
                self.assertNotIn(forbidden,conf)
            self.assertEqual("microphone=(self)" in conf,asr)
            self.assertEqual("client_max_body_size 960000;" in conf,asr)
            self.assertEqual("proxy_set_header X-Amadeus-ASR-Consent" in conf,asr)
            self.assertEqual("/api/formal-web/paid/send" in conf,paid)
        for p in ("internal","formal-web"):
            with self.assertRaises(ValueError):edge.render(LOOPBACK,18443,19444,profile=p,asr=True,loopback_rehearsal=True)


@unittest.skipUnless(sys.platform.startswith("linux") and os.geteuid()!=0 and shutil.which("openssl"),"real nginx TLS requires nonroot Linux")
class TLS313(unittest.TestCase):
    def exercise(self,fixture,klass,run,*,paid=False,asr=False):
        klass.setUpClass();self.addCleanup(klass.doClassCleanups)
        h=klass();self.addCleanup(h.doCleanups);h.setUp()
        with nginx_binary(self) as nginx,ExitStack() as st:
            bind={};case=self
            def browser(server,ca):
                case.assertEqual(server.server_address[0],LOOPBACK)
                # The actual mount is identical through both edges. The default
                # still refuses these routes and never allows the microphone.
                default=st.enter_context(running_edge(case,nginx,server.server_port,ca,profile="shared-pc"))
                q=Client(default)
                code,hdr,_=q.req("GET","/");case.assertEqual((code,hdr["Permissions-Policy"]),(200,DENY))
                for path in (edge.ASR,*edge.SHARED_PAID_POST,edge.WORKER):case.assertEqual(q.req("POST",path,{})[0],404)
                case.assertEqual(q.req("GET","/formal-web")[0],404)
                endpoint=st.enter_context(running_edge(case,nginx,server.server_port,ca,profile="shared-pc",paid_web=paid,asr=asr))
                bind.update(old=server.server_port,edge=endpoint,ca=ssl.create_default_context(cafile=str(ca)))
                class Browser(OriginalBrowser):
                    def post(self,path,data):
                        result=super().post(path,data)
                        if path=="login" and result[0]==200:
                            q=Client(endpoint);q.cookie=self.headers["Cookie"];q.csrf=self.headers["X-CSRF-Token"]
                            case.assertEqual(q.req("GET","/")[1]["Permissions-Policy"],MIC if asr else DENY)
                            case.assertEqual(q.req("GET","/api/state")[1]["Permissions-Policy"],DENY)
                            case.assertEqual(q.req("POST",edge.WORKER,{},headers={"Authorization":"Bearer "+"a"*43},session=False,origin=False)[0],404)
                            for denied in ("/api/admin/status","/api/sync","/api/qq/send","/api/live/private/mode","/api/live/vision/frame","/api/formal-web/text","/api/formal-web/speech"):
                                case.assertEqual(q.req("POST",denied,{})[0],404)
                            if paid:
                                code,headers,body=q.req("GET","/formal-web");case.assertEqual(code,200)
                                case.assertEqual(headers["Permissions-Policy"],DENY);case.assertIn(b'id="charge"',body)
                                case.assertEqual(q.req("GET","/formal-web.js")[0],200)
                                for path in ("paid/review","paid/send"):
                                    for kw in ({"session":False},{"origin":False},{"headers":{"X-CSRF-Token":"invalid"}}):
                                        case.assertIn(q.req("POST","/api/formal-web/"+path,{},**kw)[0],(401,403))
                                case.assertEqual(q.req("POST",edge.ASR,{})[0],404)
                            if asr:
                                hdr={"Content-Type":"application/octet-stream","X-Amadeus-ASR-Consent":CONSENT}
                                def send(raw=b"\0\0",**kw):return q.req("POST",edge.ASR,raw=raw,**kw)[0]
                                case.assertEqual(q.req("GET","/formal-web")[0],404)
                                case.assertEqual(send(headers=hdr,session=False),401)
                                case.assertEqual(send(headers=hdr,origin=False),403)
                                case.assertEqual(send(headers={**hdr,"X-CSRF-Token":"bad"}),403)
                                case.assertEqual(send(headers={**hdr,"Content-Type":"application/json"}),415)
                                case.assertEqual(send(headers={**hdr,"X-Amadeus-ASR-Consent":"not-confirmed"}),403)
                                case.assertEqual(send(b"\0"*960002,headers=hdr),413)
                                case.assertEqual(send(b"\0"*3,headers=hdr),400)
                                with closing(HTTPSConnection(LOOPBACK,endpoint.port,context=endpoint.ssl,timeout=10)) as c:
                                    c.putrequest("POST",edge.ASR)
                                    for k,v in (("Origin",endpoint.origin),("Cookie",q.cookie),("X-CSRF-Token",q.csrf),("Content-Type","application/octet-stream"),("Content-Length","2"),("X-Amadeus-ASR-Consent",CONSENT),("X-Amadeus-ASR-Consent",CONSENT)):c.putheader(k,v)
                                    c.endheaders(b"\0\0");r=c.getresponse();case.assertIn(r.status,(400,403));r.read()
                        return result
                return Browser(NS(origin=endpoint.origin,server_port=endpoint.port),endpoint.ca)
            class Connection:
                """Only fixture worker accesses 127.0.0.1 directly; every browser request reaches edge."""
                def __init__(self,host,port,**kw):case.assertEqual(host,LOOPBACK);case.assertEqual(port,bind["old"]);self.kw=kw;self.conn=None
                def request(self,method,path,*args,**kw):
                    worker=path==edge.WORKER
                    opts={**self.kw,"context":bind["ca"] if worker else bind["edge"].ssl}
                    self.conn=HTTPSConnection(LOOPBACK,bind["old"] if worker else bind["edge"].port,**opts)
                    return self.conn.request(method,path,*args,**kw)
                def getresponse(self):return self.conn.getresponse()
                def close(self):
                    if self.conn:self.conn.close()
            with mock.patch.object(fixture,"Browser",side_effect=browser),mock.patch.object(fixture,"HTTPSConnection",side_effect=Connection):run(h)
            self.assertIn("edge",bind)
    def test_shared_paid_signed_quote_then_explicit_charge_and_revoke(self):
        from tests import test_web_component_shared_paid311 as fixture
        self.exercise(fixture,fixture.SharedPaid311,lambda h:h.exercise("each-current-turn-when-unavailable"),paid=True)
    def test_shared_asr_only_draft_and_pending_revocation(self):
        from tests import test_web_component_shared_pc293 as fixture
        self.exercise(fixture,fixture.Shared293,lambda h:h.exercise("web",asr=True),asr=True)
