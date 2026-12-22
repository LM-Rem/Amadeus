"""W4 independent PC browser transport: synthetic TLS, only loopback, through its CLI."""
from contextlib import closing, contextmanager
from http.client import HTTPSConnection
import json
import os
from pathlib import Path
from queue import Empty, Queue
import re
import shutil
import ssl
import subprocess
import sys
import time
from tempfile import TemporaryDirectory
from threading import Thread
from unittest import TestCase, skipUnless
from unittest.mock import patch
from uuid import uuid4

from amadeus import web_lan
from tests.test_web_integration import Client, op
from tests.test_web_sync_integration import node_cli


_ROOT = Path(__file__).resolve().parents[1]
_PASS = "synthetic-PC-only-passphrase"
_OPENSSL = shutil.which("openssl")
if not _OPENSSL and (git := shutil.which("git")):
    bundled = Path(git).parent.parent / "mingw64" / "bin" / "openssl.exe"
    if bundled.is_file():
        _OPENSSL = str(bundled)
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


class SelectionTest(TestCase):
    def test_only_explicit_rfc1918_address_can_be_selected(self):
        self.assertEqual(web_lan.selected_address(), "127.0.0.1")
        for ip in ("10.1.2.3", "172.16.3.7", "172.31.254.11", "192.168.1.6"):
            with self.subTest(ip=ip), self.assertRaises(ValueError):
                web_lan.selected_address(ip)
            self.assertEqual(web_lan.selected_address(ip, allow_lan=True), ip)
        for ip in ("0.0.0.0", "::", "localhost", "home.local", "127.0.0.1", "169.254.0.2",
                   "172.32.0.3", "203.0.113.8", "192.168.0.0", "192.168.255.255"):
            with self.subTest(ip=ip), self.assertRaises(ValueError):
                web_lan.selected_address(ip, allow_lan=True)

    def test_own_password_and_tls_are_required_before_any_listener(self):
        with patch.dict(os.environ, {"AMADEUS_WEB_PASSWORD": _PASS, "AMADEUS_SYNC_TOKEN": "z" * 34}):
            for password in (None, "", "short", " " * 20, _PASS, "z" * 34):
                with self.subTest(password_length=len(password or "")), self.assertRaisesRegex(ValueError, "separate_pc"):
                    web_lan.make_server("unused", password, "unused-crt", "unused-key")
            with self.assertRaises(FileNotFoundError):
                web_lan.make_server("unused", _PASS + "-different", "missing-pc-lan-cert", "missing-pc-lan-key")


@contextmanager
def _cli(folder, env):
    command = [sys.executable, "-B", "-X", "utf8", "-m", "amadeus.web_lan",
               "--db", str(folder / "synthetic.sqlite3"), "--port", "0",
               "--cert", str(folder / "server.pem"), "--key", str(folder / "server-key.pem")]
    with subprocess.Popen(command, cwd=_ROOT, env={**env, "AMADEUS_PC_PASSWORD": _PASS},
                          stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                          encoding="utf-8", errors="replace", creationflags=_NO_WINDOW) as child:
        line = Queue(maxsize=1)
        reader = Thread(target=lambda: line.put(child.stdout.readline()), daemon=True)
        reader.start()
        try:
            try:
                ready = line.get(timeout=12)
            except Empty:
                raise AssertionError("PC HTTPS CLI did not report readiness") from None
            address = re.search(r"https://127\.0\.0\.1:(\d{1,5})/", ready)
            if not address:
                raise AssertionError("PC HTTPS CLI failed preflight: " + ready.strip())
            yield int(address[1])
        finally:
            if child.poll() is None:
                child.terminate()
                try:
                    child.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    child.kill()
                    child.wait(timeout=5)
            reader.join(2)


def _call(port, ctx, path, data=None, *, cookie=None, csrf=None, headers=None):
    custom = {"Origin": f"https://127.0.0.1:{port}", **(headers or {})}
    if cookie:
        custom["Cookie"] = cookie
    if csrf:
        custom["X-CSRF-Token"] = csrf
    payload = json.dumps(data).encode() if data is not None else None
    if payload is not None:
        custom["Content-Type"] = "application/json"
    with closing(HTTPSConnection("127.0.0.1", port, timeout=5, context=ctx)) as conn:
        conn.request("POST" if data is not None else "GET", path, payload, custom)
        response = conn.getresponse()
        body = response.read()
        if response.headers.get_content_type() == "application/json":
            body = json.loads(body)
        return response.status, response.headers, body


@skipUnless(_OPENSSL, "needs an existing OpenSSL CLI to make temporary loopback-only test material")
class TlsCliTest(TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory(prefix="amadeus-pc-https-")))
        self.env = os.environ.copy()
        for name in ("AMADEUS_WEB_PASSWORD", "AMADEUS_SYNC_TOKEN", "AMADEUS_PC_PASSWORD",
                     "SSLKEYLOGFILE", "OPENSSL_CONF", "SSL_CERT_FILE", "SSL_CERT_DIR"):
            self.env.pop(name, None)
        subprocess.run([_OPENSSL, "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1",
                        "-subj", "/CN=Amadeus ephemeral fixture", "-addext", "subjectAltName=IP:127.0.0.1",
                        "-keyout", str(self.folder / "server-key.pem"), "-out", str(self.folder / "server.pem")],
                       env=self.env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                       timeout=15, check=True, creationflags=_NO_WINDOW)
        self.ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        self.ctx.load_verify_locations(cafile=str(self.folder / "server.pem"))

    def test_listener_cold_start_needs_no_dns(self):
        with patch("socket.getfqdn", side_effect=AssertionError("unexpected reverse DNS")):
            with web_lan.make_server(self.folder / "pc.sqlite3", _PASS, self.folder / "server.pem",
                                     self.folder / "server-key.pem") as server:
                self.assertEqual(server.server_address[0], "127.0.0.1")
                self.assertEqual(server.origin, f"https://127.0.0.1:{server.server_port}")

    def _login(self, port):
        status, headers, session = _call(port, self.ctx, "/api/login", {
            "password": _PASS, "device_name": "合成浏览器"})
        self.assertEqual(status, 200, session)
        pieces = [p.strip() for p in headers["Set-Cookie"].split(";")]
        self.assertTrue(pieces[0].startswith("__Host-"))
        self.assertTrue({"Secure", "HttpOnly", "SameSite=Strict", "Path=/"}.issubset(pieces))
        self.assertFalse(any(piece.lower().startswith("domain=") for piece in pieces))
        self.assertEqual((session["node"], session["standalone_pc"]), ("pc", True))
        return pieces[0], session["csrf"]

    def test_trusted_https_browser_boundaries_and_logout(self):
        with _cli(self.folder, self.env) as port:
            with self.assertRaises(ssl.SSLCertVerificationError):
                _call(port, ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT), "/")
            for path in ("/", "/app.js", "/style.css"):
                self.assertEqual(_call(port, self.ctx, path)[0], 200, path)
            self.assertEqual(_call(port, self.ctx, "/api/state")[0], 401)
            login = {"password": _PASS, "device_name": "fixture"}
            self.assertEqual(_call(port, self.ctx, "/api/login", login,
                                   headers={"Host": "wrong.home"})[0], 403)
            self.assertEqual(_call(port, self.ctx, "/api/login", login,
                                   headers={"Origin": f"http://127.0.0.1:{port}"})[0], 403)
            self.assertEqual(_call(port, self.ctx, "/api/login", dict(login, password="different"))[0], 401)
            cookie, csrf = self._login(port)
            self.assertEqual(_call(port, self.ctx, "/api/compute", cookie=cookie)[0], 200)
            for path in ("/api/sync", "/internal/compute", web_lan.web._wire.ROUTE):
                self.assertEqual(_call(port, self.ctx, path, {}, cookie=cookie, csrf=csrf)[0], 404)
            self.assertEqual(_call(port, self.ctx, "/api/logout", {}, cookie=cookie)[0], 403)
            status, headers, _ = _call(port, self.ctx, "/api/logout", {}, cookie=cookie, csrf=csrf)
            self.assertEqual(status, 200)
            self.assertIn("Max-Age=0", headers["Set-Cookie"])
            self.assertEqual(_call(port, self.ctx, "/api/state", cookie=cookie)[0], 401)

    def test_no_cloud_local_write_reopen_and_reauthenticate(self):
        event = {"op_id": str(uuid4()), "title": "合成日程", "date": "2037-08-02"}
        with _cli(self.folder, self.env) as port:
            cookie, csrf = self._login(port)
            status, _, state = _call(port, self.ctx, "/api/agenda", event, cookie=cookie, csrf=csrf)
            self.assertEqual(status, 200, state)
            self.assertEqual(state["agenda"][0]["date"], event["date"])
        with _cli(self.folder, self.env) as port:
            old_value = cookie.split("=", 1)[1]
            self.assertEqual(_call(port, self.ctx, "/api/state",
                                   cookie=f"__Host-amadeus_pc_{port}={old_value}")[0], 401)
            fresh, _ = self._login(port)
            status, _, state = _call(port, self.ctx, "/api/state", cookie=fresh)
            self.assertEqual(status, 200, state)
            self.assertEqual([(a["title"], a["date"]) for a in state["agenda"]], [(event["title"], event["date"])])

    def test_selected_fixture_turn_is_saved_offline_and_idempotent_after_restart(self):
        model = "fixture-b"
        turn = {"op_id": str(uuid4()), "model": model, "text": "合成文字，不含真实记录"}
        with _cli(self.folder, self.env) as port:
            cookie, csrf = self._login(port)
            auth = {"cookie": cookie, "csrf": csrf}
            deadline = time.monotonic() + 6
            while True:
                status, _, catalog = _call(port, self.ctx, "/api/compute", cookie=cookie)
                self.assertEqual(status, 200, catalog)
                if model in catalog["models"]:
                    break
                self.assertLess(time.monotonic(), deadline, "local synthetic model not registered")
                time.sleep(.04)
            self.assertEqual((catalog["backend"], catalog["standalone"]), ("mock", True))
            status, _, job = _call(port, self.ctx, "/api/compute/start", turn, **auth)
            self.assertEqual(status, 200, job)
            deadline = time.monotonic() + 8
            while job["status"] in ("queued", "running"):
                self.assertLess(time.monotonic(), deadline, job)
                time.sleep(.05)
                status, _, job = _call(port, self.ctx, "/api/compute/status", {"op_id": turn["op_id"]}, **auth)
                self.assertEqual(status, 200, job)
            self.assertEqual((job["model"], job["status"]), (model, "done"))
        with _cli(self.folder, self.env) as port:
            cookie, csrf = self._login(port)
            status, _, job = _call(port, self.ctx, "/api/compute/start", turn, cookie=cookie, csrf=csrf)
            self.assertEqual(status, 200, job)
            self.assertEqual(job["status"], "done")
            status, _, state = _call(port, self.ctx, "/api/state", cookie=cookie)
            self.assertEqual(status, 200, state)
            self.assertEqual([m["role"] for m in state["messages"]], ["user", "assistant"])
            self.assertEqual(state["messages"][0]["text"], turn["text"])
            self.assertIn(model, state["messages"][1]["text"])

    def test_stopped_standalone_replica_rejoins_explicit_pair_then_reopens_offline(self):
        agenda = op(title="合成跨入口日程", date="2037-08-02")
        with _cli(self.folder, self.env) as port:
            cookie, csrf = self._login(port)
            status, _, local = _call(port, self.ctx, "/api/agenda", agenda, cookie=cookie, csrf=csrf)
            self.assertEqual(status, 200, local)
            item = local["agenda"][0]["id"]

        def wait_for(client, test):
            deadline = time.monotonic() + 12
            while True:
                state = client.api("state")
                if test(state):
                    return state
                self.assertLess(time.monotonic(), deadline, state.get("sync"))
                time.sleep(.06)

        # A deliberate mode change after stopping the HTTPS process, never simultaneous writers.
        key = "temporary-synthetic-peer-secret-37"
        with node_cli(self.folder / "cloud.sqlite3", "cloud", "fixture-cloud", key) as cloud_url:
            with node_cli(self.folder / "synthetic.sqlite3", "pc", "fixture-pc", key, peer=cloud_url) as pc_url:
                pc, cloud = Client(pc_url), Client(cloud_url)
                pc.login("fixture-pc", "fixture-PC")
                cloud.login("fixture-cloud", "fixture-cloud")
                mirrored = wait_for(cloud, lambda s: s["agenda"] == local["agenda"])
                self.assertEqual(len(mirrored["agenda"]), 1)
                cloud.api("agenda", op(id=item, title=agenda["title"], date="2037-08-09"))
                wait_for(pc, lambda s: s["sync"]["status"] == "synced" and
                         s["sync"]["pending"] == 0 and s["agenda"][0]["date"] == "2037-08-09")
        with _cli(self.folder, self.env) as port:
            cookie, _ = self._login(port)
            status, _, state = _call(port, self.ctx, "/api/state", cookie=cookie)
            self.assertEqual(status, 200, state)
            self.assertEqual([(a["id"], a["date"]) for a in state["agenda"]], [(item, "2037-08-09")])
