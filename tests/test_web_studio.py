"""Single-entry integration, isolated fixtures; never reads private assets or audio devices."""
from contextlib import closing
from http.client import HTTPConnection
from pathlib import Path
import sqlite3
import ssl
from tempfile import TemporaryDirectory
import threading
from unittest.mock import patch
from contextlib import redirect_stdout
import io
import sys
from unittest import TestCase, skipUnless

from amadeus import web_studio as studio, web_unified
from research.clients.web_host_smoke import Client as TLSClient, make_certificate, waiting
from tests.test_web_integration import Client, op
from tests.test_web_lan import _OPENSSL
from tests.test_web_transport import _serve


class StudioTests(TestCase):
    password = "synthetic-single-room-66"

    def setUp(self):
        self.tmp = Path(self.enterContext(TemporaryDirectory(prefix="amadeus-studio-test-")))
        self.db = self.tmp / "studio.db"

    def serve(self, **settings):
        s = studio.make_server(self.db, self.password, **settings)
        self.addCleanup(s.replica.stop)
        return self.enterContext(_serve(s))

    def test_http_cookie_scope_permission_and_two_session_revocation(self):
        s = self.serve()
        a, b = Client(s.origin), Client(s.origin)
        self.assertIn(b'id="studio-open"', a.get_bytes("/")[2])
        for path in ("/studio", "/studio-mic.js"):
            self.assertEqual(a.get_bytes(path)[0], 401)
        self.assertEqual(a.get_bytes("/mic")[0], 404)
        info = a.login(self.password, "Studio A")
        self.assertEqual((info["node"], info["sync_controls"], info["memory_sources"]), ("pc", False, False))
        code, _, html = a.get_bytes("/studio")
        self.assertEqual(code, 200)   # Natural browser cookie jar includes the protected document.
        self.assertIn(b'data-mic-studio="true"', html)
        self.assertEqual(a.get_bytes("/studio-mic.js")[0], 200)
        with closing(HTTPConnection("127.0.0.1", s.server_port, timeout=3)) as conn:
            conn.request("GET", "/studio", headers={"Forwarded": "proto=https"})
            self.assertEqual(conn.getresponse().status, 403)
        b.login(self.password, "Studio B")
        b.api("revoke", {"id": info["device_id"]})
        self.assertEqual(a.get_bytes("/studio")[0], 401)
        self.assertEqual(a.get_bytes("/studio-mic.js")[0], 401)
        for p in ("/api/voice/avatar/", "/api/sync", "/_private/replica/exchange", "/memory"):
            self.assertEqual(b.get_bytes(p)[0], 404)
        with b.opener.open(s.origin + "/studio", timeout=3) as r:
            self.assertIn("microphone=(self)", r.headers["Permissions-Policy"])
        with b.opener.open(s.origin + "/", timeout=3) as r:
            self.assertIn("microphone=()", r.headers["Permissions-Policy"])
        b.api("logout", {})
        self.assertEqual(b.get_bytes("/studio")[0], 401)

    def test_default_interactive_launcher_runs_real_cookie_session_then_removes_fixture(self):
        from research.clients import web_studio_launcher as launcher
        observed, errors, threads = {}, [], []
        make = studio.make_server
        def open_server(*args, **kwargs):
            observed["db"] = args[0]
            observed["server"] = make(*args, **kwargs)
            return observed["server"]
        def open_tab(url):
            def act():
                try:
                    c = Client(url.rstrip("/"))
                    c.login(self.password, "Launcher synthetic visitor")
                    self.assertIn(b'data-asr="off"', c.get_bytes("/studio")[2])
                    self.assertFalse(c.api("voice")["avatar"])
                except BaseException as exc:
                    errors.append(exc)
                finally:
                    observed["server"].shutdown()
            t = threading.Thread(target=act, daemon=True)
            threads.append(t)
            t.start()
            return True
        with (patch.object(sys, "argv", ["launcher"]), patch("builtins.input", side_effect=["", ""]),
              patch.object(launcher.getpass, "getpass", return_value=self.password),
              patch.object(launcher, "make_server", open_server),
              patch.object(launcher.webbrowser, "open_new_tab", open_tab), redirect_stdout(io.StringIO())):
            launcher.main()
        for thread in threads:
            thread.join(5)
            self.assertFalse(thread.is_alive())
        self.assertEqual(errors, [])
        self.assertFalse(observed["db"].parent.exists())

    def test_foreign_db_and_untrusted_asset_launch_refused(self):
        prior = web_unified.UnifiedPair(self.db, "pc")
        self.addCleanup(prior.stop)
        with self.assertRaisesRegex(ValueError, "not_replica_database"):
            studio.make_server(self.db, self.password)
        with self.assertRaisesRegex(ValueError, "requires_loopback_tls"):
            studio.make_server(self.tmp / "unused", self.password, model_root=self.tmp, runtime_root=self.tmp)
        self.assertFalse((self.tmp / "unused").exists())
        with self.assertRaisesRegex(ValueError, "listener"):
            studio.make_server(self.db, self.password, cert=self.tmp / "absent")
        with closing(sqlite3.connect(self.db)) as db:
            self.assertEqual(db.execute("PRAGMA application_id").fetchone()[0], web_unified._UnifiedStore._application_id)

    @skipUnless(_OPENSSL, "temporary TLS fixture requires OpenSSL")
    def test_one_pc_same_business_chat_audio_stop_withdrawal_and_restart(self):
        cert, key = make_certificate(_OPENSSL, self.tmp)
        tls = ssl.create_default_context(cafile=str(cert))
        def create():
            s = studio.make_server(self.db, self.password, cert=cert, key=key)
            self.addCleanup(s.replica.stop)
            return _serve(s)
        with create() as s:
            a, b = TLSClient(s.server_port, tls), TLSClient(s.server_port, tls)
            a.login(self.password, "Browser A")
            self.assertIn(b"/studio-mic.js", a.call("/studio")[1])
            self.assertIn(b'id="avatar-toggle"', a.call("/studio")[1])
            self.assertIn(b'id="voice-stop"', a.call("/studio")[1])
            b.login(self.password, "Browser B")
            models = waiting(lambda: a.api("compute")["models"], "fixture worker unavailable")
            question = op(text="本例仅用来试读", model=models[0])
            a.api("compute/start", question)
            waiting(lambda: a.api("compute/status", {"op_id": question["op_id"]})["status"] == "done", "no reply")
            msg = a.api("state")["messages"][-1]
            self.assertEqual(msg["role"], "assistant")
            self.assertEqual(b.api("state")["messages"][-1]["id"], msg["id"])
            ticket = a.api("voice/start", {"message_id": msg["id"]})["ticket"]
            waiting(lambda: a.api("voice/next", {"ticket": ticket, "index": 0})["status"] == "ready", "no PCM")
            b.api("voice/next", {"ticket": ticket, "index": 0}, status=404)
            a.api("voice/stop", {"ticket": ticket})
            a.api("voice/next", {"ticket": ticket, "index": 0}, status=404)
            ag = a.api("agenda", op(title="Studio bridge fixture", date="2036-03-01"))["agenda"][0]
            a.api("chat", op(text="我的日程有哪些？"))
            self.assertIn(ag["title"], str(b.api("state")["messages"]))
            b.api("delete", op(id=ag["id"]))
            self.assertNotIn(ag["title"], str(a.api("state")["messages"]))
            self.assertEqual(a.api("state")["agenda"], [])
            a.api("logout", {})
        with create() as s:
            c = TLSClient(s.server_port, tls)
            c.login(self.password, "Browser C")
            state = c.api("state")
            self.assertEqual(state["messages"][1]["id"], msg["id"])
            self.assertEqual(state["agenda"], [])
            self.assertNotIn(ag["title"], str(state["messages"]))
            c.api("voice/next", {"ticket": ticket, "index": 0}, status=404)
