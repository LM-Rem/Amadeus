"""Auth, consent and source lifecycle, over the actual unified HTTPS entry."""
from pathlib import Path
import ssl
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless
from unittest.mock import patch

from amadeus.web_unified import UnifiedPair, make_browser
from research.clients.web_host_smoke import Client, make_certificate, operation_id
from tests.test_web_lan import _OPENSSL
from tests.test_web_transport import _serve


@skipUnless(_OPENSSL, "requires disposable loopback certificate")
class BrowserMemoryTests(TestCase):
    def setUp(self):
        self.dir = Path(self.enterContext(TemporaryDirectory(prefix="amadeus-mem57-")))
        self.cert, self.key = make_certificate(_OPENSSL, self.dir)
        self.pair = UnifiedPair(self.dir / "fixture.db", "cloud")
        self.server = self.enterContext(_serve(make_browser(self.pair, "synthetic-loopback-only-57", self.cert, self.key)))
        self.client = self.new()
        self.other = self.new()
        for c in (self.client, self.other):
            info = c.login("synthetic-loopback-only-57", "fixture")
            self.assertTrue(info["memory_sources"])
        self.title = "合成范围核对"
        self.id = self.other.api("agenda", {"op_id":operation_id(),"title":self.title,
                                            "date":"2036-04-03"})["agenda"][0]["id"]
        self.other.api("agenda", {"id":self.id,"op_id":operation_id(),"title":self.title,"date":"2036-04-09"})

    def new(self):
        return Client(self.server.server_port,ssl.create_default_context(cafile=str(self.cert)))

    def scope(self):
        rev = self.client.api("memory/sources",{})["revision"]
        return {"query":self.title,"message_ids":[],"agenda_ids":[self.id],"revision":rev}

    def test_authenticated_static_and_default_denial(self):
        c = self.new()
        for path in ("/memory","/memory.css","/memory.js","/api/memory/revision"):
            self.assertEqual(c.call(path)[0],401)
            self.assertEqual(self.client.call(path)[0],200)
        c.api("memory/sources",{},status=401)
        self.assertEqual(self.client.call("/api/memory/preview")[0],404)
        self.assertEqual(self.client.call("/memory?query=secret")[0],404)
        self.client.csrf=""
        self.client.api("memory/sources",{},status=403)
        self.other.origin="https://other.invalid"
        self.other.api("memory/prepare",{},status=403)
        self.server.memory_sources=False
        for path in ("/memory","/api/memory/revision"):
            self.assertEqual(self.client.call(path)[0],404)
        self.assertEqual(self.client.call("/api/memory/clear",{})[0],404)

    def test_one_shot_session_specific_consent_and_no_text_or_voice_job(self):
        c=self.client
        signal = self.server.compute.hub
        preview=lambda fields,code=200:c.api("memory/preview",fields,status=code)
        query=self.scope()
        preview(query,403)
        c.api("memory/prepare",{**query,"private":False,"allow_local":True},status=400)
        def permit():
            return c.api("memory/prepare",query)["ticket"]
        t=permit()
        self.other.api("memory/preview",{**query,"ticket":t},status=403)
        r=preview({**query,"ticket":t})
        self.assertEqual([(x["kind"],x["scheduled_date"]) for x in r["evidence"]],
                         [("agenda_original","2036-04-03"),("agenda_current","2036-04-09")])
        self.assertEqual(self.other.api("state")["messages"],[])
        self.assertIs(self.server.compute.hub,signal)
        preview({**query,"ticket":t},403)
        t=permit()
        preview({**query,"query":"new","ticket":t},403)
        t=permit()
        c.api("memory/clear",{})
        preview({**query,"ticket":t},403)
        t=permit()
        with patch("amadeus.web_memory_browser._TTL",-1):
            t=permit()
        preview({**query,"ticket":t},403)

    def test_revision_deletion_and_revoked_login_fail_closed(self):
        c=self.client
        q=self.scope()
        t=c.api("memory/prepare",q)["ticket"]
        self.other.api("delete",{"id":self.id,"op_id":operation_id()})
        current=c.api("memory/revision")
        self.assertGreater(current["revision"],q["revision"])
        c.api("memory/preview",{**q,"ticket":t},status=409)
        self.assertNotIn(self.id,[a["id"] for a in c.api("memory/sources",{})["agenda"]])
        q["revision"]=current["revision"]
        t=c.api("memory/prepare",q)["ticket"]
        self.assertEqual(c.api("memory/preview",{**q,"ticket":t})["evidence"],[])
        t=c.api("memory/prepare",q)["ticket"]
        self.other.api("revoke",{"id":c.device})
        c.api("memory/preview",{**q,"ticket":t},status=401)
        c.api("memory/revision",status=401)

