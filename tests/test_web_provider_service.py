"""No real credentials, DNS, device inputs or provider calls. Locked local test PKI."""
from contextlib import closing, redirect_stdout
import io
import json
import os
from pathlib import Path
import sqlite3
import ssl
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless
from unittest.mock import patch

from amadeus import web_provider_service as svc
from amadeus.web_cloud_budget import RequestBudget
from research.clients.web_host_smoke import Client, make_certificate, waiting
from tests.test_web_integration import op
from tests.test_web_lan import _OPENSSL
from tests.test_web_transport import _serve


class Portable(TestCase):
    def test_fixed_redacted_profiles(self):
        for value in (False, True):
            result = svc.public_status(value)
            self.assertFalse(result["historyToProvider"] or result["publicListener"] or result["startupProbe"])
            self.assertFalse(result["providerBillingVerifiedHere"])
            self.assertEqual(result["tts"], "mock")
        self.assertEqual(svc.public_status(True)["textModel"], "qwen-flash")
        with self.assertRaises(ValueError):
            svc.main(["--key", "sample-never-recorded"])


@skipUnless(sys.platform.startswith("linux") and _OPENSSL and getattr(os, "geteuid", lambda: 0)() != 0,
            "ordinary Linux account and disposable local OpenSSL required")
class Mounted(TestCase):
    def setUp(self):
        home = Path(self.enterContext(TemporaryDirectory()))
        self.creds, self.state = home / "credentials", home / "synthetic"
        for p in (self.creds, self.state):
            p.mkdir(mode=0o700)
        public, private = make_certificate(_OPENSSL, home)
        for path, new in ((public, "cert.pem"), (private, "key.pem")):
            dest = self.creds / new
            dest.write_bytes(path.read_bytes())
            dest.chmod(0o400)
        self.password, self.key = "fixture-browser-pass-73", "fixture-billing-token-73"
        self.write("password", self.password)
        svc.init(self.state)
        self.ctx = ssl.create_default_context(cafile=str(self.creds / "cert.pem"))
        self.cfg = {"version":1, "workspace":"ws-synthetic-73", "mode":"current-text",
                    "provider_billing_stop":"operator-verified"}
        self.records = []

    def write(self, name, data):
        p = self.creds / name
        if p.exists():
            p.chmod(0o600)
        p.write_text(data, "utf8")
        p.chmod(0o400)

    def configure(self):
        self.write("dashscope.key", self.key)
        self.write("provider-policy.json", json.dumps(self.cfg))

    def transport(self, host, path, body, token, guard):
        self.assertEqual(token, self.key)
        self.records.append((host, path, json.loads(body)))
        return json.dumps({"model":"qwen-flash","choices":[{"finish_reason":"stop","message":{"role":"assistant",
            "content":json.dumps({"ja":"紙を折ります。","zh":"我来折纸。"},ensure_ascii=False)}}]}).encode()

    def test_mock_never_inspects_key_status_never_dials_and_admission_cannot_reset(self):
        with svc.open_service(self.state,self.creds,port=0,transport=self.transport) as server:
            self.assertFalse(server.provider_enabled)
            self.assertEqual((server.server_address[0], server.sync_controls, server.memory_sources), ("127.0.0.1", False, False))
            with self.assertRaises(OSError):
                with svc.open_service(self.state,self.creds,port=0): pass
        with self.assertRaises(ValueError):
            svc.init(self.state)
        self.configure()
        real_read=svc.credential
        def checked(d,n,limit):
            if n != "provider-policy.json":
                self.fail("Status tried to open a secret")
            return real_read(d,n,limit)
        out=io.StringIO()
        oldmask=os.umask(0o077)
        try:
            with patch.dict(os.environ,{"STATE_DIRECTORY":str(self.state), "CREDENTIALS_DIRECTORY":str(self.creds)}), \
                    patch.object(svc,"credential",side_effect=checked), redirect_stdout(out):
                svc.main(["check"])
        finally:
            os.umask(oldmask)
        self.assertNotIn(self.cfg["workspace"], out.getvalue())
        self.assertNotIn(self.key, out.getvalue())
        self.assertTrue(json.loads(out.getvalue())["profile"]=="explicit-current-text")
        (self.state/"budget.sqlite3").unlink()
        with self.assertRaises((ValueError, OSError)):
            with svc.open_service(self.state,self.creds,port=0): pass
        self.assertFalse((self.state/"budget.sqlite3").exists())
        self.assertEqual(self.records,[])
        RequestBudget.create(self.state/"budget.sqlite3",daily=svc.DAILY,monthly=svc.MONTHLY)
        (self.state/"cloud.db").write_bytes(b"")
        with self.assertRaises(ValueError):
            with svc.open_service(self.state,self.creds,port=0): pass
        self.assertEqual((self.state/"cloud.db").stat().st_size, 0)
        with closing(sqlite3.connect(self.state/"cloud.db")) as other:
            other.execute("PRAGMA application_id=0x414d5531")  # legitimate #50/#60, not for this service
        with self.assertRaises(ValueError):
            with svc.open_service(self.state,self.creds,port=0): pass
        with closing(sqlite3.connect(self.state/"cloud.db")) as other:
            self.assertEqual(other.execute("PRAGMA application_id").fetchone()[0],0x414d5531)

    def test_conflicting_provider_files_workspace_permissions_and_old_state_refused(self):
        self.write("dashscope.key",self.key)
        with self.assertRaises(ValueError): svc.policy(self.creds)
        self.configure()
        for cfg in (self.cfg|{"workspace":"https://example.invalid"}, self.cfg|{"tts":True},
                    self.cfg|{"provider_billing_stop":"unknown"}, self.cfg|{"workspace":"shared"}):
            self.write("provider-policy.json",json.dumps(cfg))
            with self.assertRaises(ValueError): svc.policy(self.creds)
        self.configure()
        (self.creds/"dashscope.key").chmod(0o644)
        with self.assertRaises(ValueError):
            with svc.open_service(self.state,self.creds,port=0): pass
        self.configure()
        (self.state/"INSPECTION_ONLY").touch()
        with self.assertRaises(ValueError):
            with svc.open_service(self.state,self.creds,port=0): pass

    def test_tls_paid_request_requires_confirmed_current_input_no_historical_leak_and_durable_budget(self):
        from http.client import HTTPSConnection
        self.configure()
        for idx in range(3):
            with svc.open_service(self.state,self.creds,port=0,transport=self.transport) as service:
                with _serve(service) as server:
                    c=Client(server.server_port, self.ctx)
                    self.assertEqual(c.call("/provider73")[0],401)
                    c.login(self.password,"Synthetic browser")
                    self.assertIn(b"/provider73.js", c.call("/provider73")[1])
                    self.assertEqual(c.call("/api/voice/avatar/")[0],404)
                    self.assertEqual(c.api("voice")["backend"],"mock")
                    self.assertFalse(c.api("compute")["models"])
                    if idx==0:
                        c.api("agenda",op(title="NEVER_EXPORT_AGENDA",date="2040-02-12"))
                        c.api("chat",op(text="NEVER_EXPORT_TURN"))
                    question=op(model="qwen-flash",text=f"NEW CURRENT TEXT {idx}")
                    c.api("compute/start",question,status=403)
                    self.assertEqual(len(self.records), min(idx,2))
                    waiting(lambda: server.compute.hub.catalog(), "worker not ready")
                    def send(csrf):
                        with closing(HTTPSConnection("127.0.0.1",c.port,context=self.ctx)) as conn:
                            conn.request("POST","/api/compute/start",json.dumps(question),{"Content-Type":"application/json",
                                "Origin":c.origin, "X-CSRF-Token":csrf, "Cookie":c.cookie, "X-Amadeus-Submit":svc.AGREE})
                            r=conn.getresponse();r.read();return r.status
                    self.assertEqual(send("bad"),403)
                    self.assertEqual(send(c.csrf),200)
                    def end():
                        result=c.api("compute/status",{"op_id":question["op_id"]})["status"]
                        return result if result not in ("running","queued") else None
                    self.assertEqual(waiting(end,"turn pending"),"done" if idx<2 else "failed")
            self.assertEqual(len(self.records), min(idx+1,2))
        for i,(host,path,body) in enumerate(self.records):
            self.assertEqual((host,path),("ws-synthetic-73.cn-beijing.maas.aliyuncs.com","/compatible-mode/v1/chat/completions"))
            self.assertEqual(body["messages"][1], {"role":"user","content":f"NEW CURRENT TEXT {i}"})
            self.assertEqual(len(body["messages"]),2)
            self.assertNotIn("NEVER_EXPORT",str(body))
            self.assertFalse(body["enable_search"] or body["enable_thinking"])
        self.assertEqual(RequestBudget(self.state/"budget.sqlite3").usage()["remaining"],0)
