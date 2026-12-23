"""Independent PC shared-shell contracts. Synthetic loopback only; never open production state."""
from contextlib import closing
from html.parser import HTMLParser
from http.client import HTTPSConnection
from pathlib import Path
import ssl
import tempfile
import unittest

from amadeus import web_live_replication as pc
from research.clients.web_host_smoke import Client, make_certificate
from research.clients.web_tls_fixture import _openssl_bin
from tests.test_web_transport import _serve


class Page(HTMLParser):
    def __init__(self, data):
        super().__init__()
        self.ids = {}
        self.body = {}
        self.scripts, self.styles = [], []
        self.feed(data.decode("utf-8"))

    def handle_starttag(self, tag, attrs):
        values = dict(attrs)
        if "id" in values:
            assert values["id"] not in self.ids, "duplicate id"
            self.ids[values["id"]] = (tag, values)
        if tag == "script":
            self.scripts.append(values)
        if tag == "link" and values.get("rel") == "stylesheet":
            self.styles.append(values["href"])
        if tag == "body":
            self.body = values


class SharedShell(unittest.TestCase):
    def test_structure_uses_cloud_layout_and_closed_capabilities(self):
        cloud = Page((pc._LIVE_UI/"index.html").read_bytes())
        shared = Page(pc._shared_index(False))
        self.assertEqual(shared.body["data-pc-mode"], "shared")
        self.assertEqual(shared.styles, cloud.styles + ["/pc_shared157.css"])
        self.assertTrue(cloud.ids.keys() <= shared.ids.keys())
        for name in cloud.ids:
            self.assertEqual(cloud.ids[name][0], shared.ids[name][0], name)
            self.assertEqual(cloud.ids[name][1].get("class"), shared.ids[name][1].get("class"), name)
        self.assertEqual(shared.ids.keys()-cloud.ids.keys(), {
            "pc-sync-status", "pc-sync-toggle", "pc-sync-now", "pc-model-refresh", "pc-asr-host"})
        self.assertTrue(all("defer" in el for el in shared.scripts))
        self.assertEqual([el["src"] for el in shared.scripts], [
            "/pc-stage.js", "/pc-followup.js", "/pc_shared_media157.js", "/pc_shared157.js"])
        for name in ("btn-mic", "btn-file141", "btn-video", "btn-video147", "btn-screen",
                     "set-api-key", "set-base-url", "set-vision", "set-clear-key", "set-provider",
                     "tab-memory", "tab-reflection"):
            self.assertIn("disabled", shared.ids[name][1], name)
        self.assertIn("hidden", shared.ids["pc-asr-host"][1])
        self.assertNotIn("data-pc-mode", cloud.body)
        self.assertEqual([el["src"] for el in cloud.scripts], ["/reflection127.js","/visual128.js","/live.js"])

    @classmethod
    def setUpClass(cls):
        try:
            exe = _openssl_bin()
        except FileNotFoundError as exc:
            raise unittest.SkipTest(str(exc)) from None
        tmp = tempfile.TemporaryDirectory(prefix="amadeus158-cert-")
        cls.addClassCleanup(tmp.cleanup)
        cls.cert, cls.key = make_certificate(exe, Path(tmp.name).resolve())
        cls.tls = ssl.create_default_context(cafile=str(cls.cert))

    def server(self, **opts):
        root = Path(self.enterContext(tempfile.TemporaryDirectory(prefix="amadeus158-state-"))).resolve()/"pc"
        pc.init_pc(root)
        self.password = "amadeus158-synthetic-only"
        s = self.enterContext(pc.open_pc(root,self.password,self.cert,self.key,**opts))
        self.enterContext(_serve(s))
        return s, Client(s.server_port,self.tls)

    def test_shared_real_https_always_local_minimal_static(self):
        s, c = self.server(frontend="shared")
        self.assertEqual(c.call("/")[0],200)
        self.assertEqual(c.call("/live.css")[:2], (200,(pc._LIVE_UI/"live.css").read_bytes()))
        self.assertEqual(c.call("/pc_shared157.css")[:2], (200,(pc._LIVE_UI/"pc_shared157.css").read_bytes()))
        for url in ("/pc_shared_media157.js","/pc_shared157.js"):
            self.assertEqual(c.call(url)[:2], (200,(pc._LIVE_UI/url[1:]).read_bytes()), url)
        for path in ("/live.js","/visual128.js","/reflection127.js","/current76","/style.css","/app.js",
                     "/api/settings","/api/devices","/asr134.js","/index.html"):
            self.assertEqual(c.call(path)[0],404,path)
        self.assertEqual(c.call("/api/session")[0],401)
        self.assertEqual(c.call("/pc-stage-frame")[0],401)
        with closing(HTTPSConnection("127.0.0.1", s.server_port, context=self.tls, timeout=4)) as conn:
            conn.request("GET","/live.css",headers={"Origin":"https://example.invalid"})
            self.assertEqual(conn.getresponse().status,403)
        with closing(HTTPSConnection("127.0.0.1", s.server_port, context=self.tls, timeout=4)) as conn:
            conn.request("GET","/")
            response=conn.getresponse()
            self.assertIn("connect-src 'self'",response.getheader("Content-Security-Policy"))
            self.assertIn("camera=()",response.getheader("Permissions-Policy"))
            self.assertIn("microphone=()",response.getheader("Permissions-Policy"))
        c.login(self.password,"Synthetic shared PC")
        self.assertEqual(c.call("/pc-stage-frame")[0],200)
        self.assertFalse(c.api("session")["pc_asr"])
        self.assertEqual(c.api("state")["agenda"],[])

    def test_asr_explicitly_enters_local_shell_only_when_configured(self):
        s,c=self.server(frontend="shared",ollama_models=("synthetic-disabled",),local_asr=True)
        page=Page(c.call("/")[1])
        self.assertIn("/asr134.js",[el["src"] for el in page.scripts])
        self.assertNotIn("disabled",page.ids["btn-mic"][1])
        self.assertEqual(c.call("/asr134.js")[0],200)
        self.assertEqual(c.call("/pc-stage-frame")[0],401)
        with closing(HTTPSConnection("127.0.0.1", s.server_port, context=self.tls, timeout=4)) as conn:
            conn.request("GET","/")
            self.assertIn("microphone=(self)",conn.getresponse().getheader("Permissions-Policy"))

    def test_legacy_default_has_no_shared_entry(self):
        _,c=self.server()
        self.assertEqual(c.call("/")[:2], (200,(pc._ASSETS/"index.html").read_bytes()))
        self.assertEqual(c.call("/app.js")[0],200)
        for path in pc._SHARED_STATIC:
            self.assertEqual(c.call(path)[0],404,path)

    def test_invalid_frontend_does_not_create_data(self):
        new=Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()/"absent"
        with self.assertRaisesRegex(ValueError,"invalid_pc_frontend"), pc.open_pc(
                new,"synthetic-no-state-158",self.cert,self.key,frontend="unknown"):
            pass
        self.assertFalse(new.exists())
